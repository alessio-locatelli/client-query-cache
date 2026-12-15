from __future__ import annotations

import os
import socket
import threading
import time
from dataclasses import asdict, replace
from typing import TYPE_CHECKING, cast, override
from urllib.parse import urlsplit

import bson
import psutil
from pymongo import monitoring
from pymongo.errors import OperationFailure

from client_query_cache._core.keys import NamespaceId
from client_query_cache._core.stream_events import CHANGE_STREAM_HISTORY_LOST_CODE
from client_query_cache._shared.coordinator import SharedCacheOwner
from client_query_cache._shared.wire import decode_key
from client_query_cache._types import NonNegativeFloat, NonNegativeInt, PositiveFloat
from client_query_cache.synchronous import _streams as sync_streams
from client_query_cache.synchronous._streams import ChangeStreamCoordinator
from development.benchmarks.stream_cost.client import (
    BenchmarkClientTopologyConfig,
    WireCompressor,
)
from development.benchmarks.stream_cost.lag_capture import (
    DEFAULT_LAG_CAPTURE_WINDOW_CONFIG,
    InvalidationLagCapture,
    LagCaptureSnapshot,
    LagCaptureWindowConfig,
)
from development.benchmarks.stream_cost.proxy import (
    DirectPathByteProxy,
    DirectPathProxyConfig,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from multiprocessing.connection import Connection

    from pymongo.monitoring import (
        CommandFailedEvent,
        CommandStartedEvent,
        CommandSucceededEvent,
    )

    from client_query_cache._core.contracts import LocalCacheCore
    from client_query_cache._shared.coordinator import (
        Message,
        OwnerConfig,
        _Connection,
    )
    from client_query_cache._shared_index import SharedOwnerCore
    from client_query_cache.synchronous._streams import DatabaseStreamSupervisor

TOPOLOGY = BenchmarkClientTopologyConfig(
    tls_enabled=False,
    compressor=WireCompressor.NONE,
    discovery_enabled=False,
    shared_connections=False,
)


class _GatedSocket:
    __slots__ = ("_running", "_socket")

    def __init__(self, destination: socket.socket, running: threading.Event) -> None:
        self._socket = destination
        self._running = running

    def send(self, chunk: memoryview) -> int:
        self._running.wait()
        return self._socket.send(chunk)


class FaultableProxy(DirectPathByteProxy):
    __slots__ = ("_running",)

    def __init__(self, config: DirectPathProxyConfig) -> None:
        super().__init__(config)
        self._running = threading.Event()
        self._running.set()

    @override
    def __exit__(self, *exc_info: object) -> None:
        self._running.set()
        super().__exit__(*exc_info)

    def pause(self) -> None:
        self._running.clear()

    def resume(self) -> None:
        self._running.set()

    def sever(self) -> None:
        with self._lock:
            sockets = tuple(self._sockets)
        for sock in sockets:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:  # pragma: lax no cover (connection teardown race)
                pass

    @override
    def _relay(
        self, source: socket.socket, destination: socket.socket, *, is_sent: bool
    ) -> None:
        gated = cast("socket.socket", _GatedSocket(destination, self._running))
        super()._relay(source, gated, is_sent=is_sent)


_LENGTH_BYTES = 4
_OP_MSG = 2013
_OP_CODE = slice(12, 16)
_COMMAND_DOCUMENT = 21


def _is_change_stream_command(message: bytearray) -> bool:
    if int.from_bytes(message[_OP_CODE], "little") != _OP_MSG:
        return False
    length = int.from_bytes(
        message[_COMMAND_DOCUMENT : _COMMAND_DOCUMENT + _LENGTH_BYTES], "little"
    )
    match bson.decode(
        memoryview(message)[_COMMAND_DOCUMENT : _COMMAND_DOCUMENT + length]
    ):
        case {"getMore": _, "collection": "$cmd.aggregate"}:
            return True
        case {"aggregate": _, "pipeline": [{"$changeStream": _}, *_]}:
            return True
        case _:
            return False


class _ChangeStreamSource:
    __slots__ = ("_pending", "_socket", "_streams_running")

    def __init__(self, source: socket.socket, streams_running: threading.Event) -> None:
        self._socket = source
        self._streams_running = streams_running
        self._pending = bytearray()

    def recv(self, size: NonNegativeInt) -> bytes:
        chunk = self._socket.recv(size)
        self._pending += chunk
        held = False
        while len(self._pending) >= _LENGTH_BYTES:
            length = int.from_bytes(self._pending[:_LENGTH_BYTES], "little")
            if len(self._pending) < length:
                break
            held = held or (
                not self._streams_running.is_set()
                and _is_change_stream_command(self._pending[:length])
            )
            del self._pending[:length]
        if held:
            self._streams_running.wait()
        return chunk


class ChangeStreamFaultProxy(FaultableProxy):
    __slots__ = ("_streams_running",)

    def __init__(self, config: DirectPathProxyConfig) -> None:
        super().__init__(config)
        self._streams_running = threading.Event()
        self._streams_running.set()

    @override
    def __exit__(self, *exc_info: object) -> None:
        self._streams_running.set()
        super().__exit__(*exc_info)

    def pause_change_streams(self) -> None:
        self._streams_running.clear()

    @override
    def resume(self) -> None:
        self._streams_running.set()
        super().resume()

    @override
    def _relay(
        self, source: socket.socket, destination: socket.socket, *, is_sent: bool
    ) -> None:
        if is_sent:
            source = cast(
                "socket.socket", _ChangeStreamSource(source, self._streams_running)
            )
        super()._relay(source, destination, is_sent=is_sent)


def proxy_config_for(uri: str) -> DirectPathProxyConfig:
    address = urlsplit(uri)
    assert address.hostname is not None
    assert address.port is not None
    return DirectPathProxyConfig(TOPOLOGY, address.hostname, address.port)


def proxy_for(uri: str) -> FaultableProxy:
    return FaultableProxy(proxy_config_for(uri))


def process_sample() -> Message:
    process = psutil.Process()
    cpu = process.cpu_times()
    memory = process.memory_full_info()
    return {
        "pid": process.pid,
        "cpu_seconds": cpu.user + cpu.system,
        "pss_bytes": memory.pss,
        "uss_bytes": memory.uss,
    }


_HISTORY_READY = threading.Event()


class OwnerCommands(monitoring.CommandListener):
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counts: dict[str, NonNegativeInt] = {}

    def _count(self, key: str) -> None:
        with self._lock:
            try:
                self._counts[key] += 1
            except KeyError:
                self._counts[key] = 1

    def started(self, event: CommandStartedEvent) -> None:
        self._count(f"{event.command_name}:requested")
        if event.command_name == "aggregate" and any(
            "$changeStream" in stage for stage in event.command["pipeline"]
        ):
            self._count("stream:opened")

    def succeeded(self, event: CommandSucceededEvent) -> None:
        self._count(f"{event.command_name}:completed")

    def failed(self, event: CommandFailedEvent) -> None:
        self._count(f"{event.command_name}:failed")

    def snapshot(self) -> dict[str, NonNegativeInt]:
        with self._lock:
            return self._counts.copy()


class StreamCore:
    __slots__ = ("_available_since", "_core", "_lock")

    enable_telemetry = True

    def __init__(self, core: SharedOwnerCore, databases: tuple[str, ...]) -> None:
        self._core = core
        self._lock = threading.Lock()
        self._available_since: dict[str, NonNegativeFloat | None] = dict.fromkeys(
            databases, time.monotonic()
        )

    def __getattr__(self, name: str) -> object:
        return getattr(self._core, name)

    def set_database_available(self, database: str, *, available: bool) -> None:
        with self._lock:
            if not available:
                self._available_since[database] = None
            self._core.set_database_available(database, available=available)
            if available and self._available_since[database] is None:
                self._available_since[database] = time.monotonic()

    def availability(self, database: str) -> tuple[bool, NonNegativeFloat | None]:
        with self._lock:
            return (
                self._core.is_database_available(database),
                self._available_since[database],
            )

    def record_stream_poll(self, database: str) -> None:
        pass

    def record_logical_event_bytes(self, database: str, count: NonNegativeInt) -> None:
        pass

    def record_invalidation_applied(
        self, database: str, raw_lag_seconds: float
    ) -> None:
        pass

    def discard_lag_samples(self, database: str) -> None:
        pass


class PausableOwner(SharedCacheOwner):
    __slots__ = ("_fresh_since", "_last_progress", "_resumes_at", "stream_core")

    def __init__(self, config: OwnerConfig) -> None:
        self._fresh_since: dict[str, NonNegativeFloat] = {}
        self._last_progress: dict[str, NonNegativeFloat] = {}
        super().__init__(config)
        self._resumes_at = 0.0
        self.stream_core = StreamCore(self.core, config.databases)
        self.streams = ChangeStreamCoordinator(
            self.client,
            cast("LocalCacheCore", self.stream_core),
            invalidation=self.policies,
            max_await_time_ms=config.max_await_time_ms,
        )

    @override
    def _publish_progress(self, database: str, now_ns: NonNegativeInt) -> None:
        now = now_ns / 1e9
        try:
            previous = self._last_progress[database]
        except KeyError:
            self._fresh_since[database] = now
        else:
            if now - previous > self.config.limits.progress_expiry_seconds:
                self._fresh_since[database] = now
        self._last_progress[database] = now
        super()._publish_progress(database, now_ns)

    def database_state(self, now: NonNegativeFloat) -> Message:
        database = self.config.databases[0]
        with self.progress._lock:
            try:
                fresh_since: NonNegativeFloat | None = self._fresh_since[database]
            except KeyError:
                fresh_since = None
            progress_fresh = self.lease_fresh(database, now)
        available, available_since = self.stream_core.availability(database)
        return {
            "available": available,
            "progress_fresh": progress_fresh,
            "available_since": available_since,
            "fresh_since": fresh_since,
        }

    def pause(self, seconds: PositiveFloat) -> NonNegativeFloat:
        self._resumes_at = time.monotonic() + seconds
        return self._resumes_at

    def _wait_if_paused(self, now: NonNegativeFloat) -> NonNegativeFloat:
        if now < self._resumes_at:
            time.sleep(self._resumes_at - now)
            return time.monotonic()
        return now

    @override
    def _accept(self) -> None:
        self._wait_if_paused(time.monotonic())
        super()._accept()

    @override
    def _flush(self, connection: _Connection) -> bool:
        self._wait_if_paused(time.monotonic())
        return super()._flush(connection)

    @override
    def _receive(self, connection: _Connection, now: NonNegativeFloat) -> None:
        super()._receive(connection, self._wait_if_paused(now))

    @override
    def _sweep(self, now: NonNegativeFloat) -> None:
        super()._sweep(self._wait_if_paused(now))

    @override
    def _drain_admission_queues(
        self,
        connections: tuple[_Connection, ...],
        max_frames: NonNegativeInt | None,
    ) -> bool:
        self._wait_if_paused(time.monotonic())
        return super()._drain_admission_queues(connections, max_frames)


def pause_owner(owner: SharedCacheOwner, seconds: PositiveFloat) -> NonNegativeFloat:
    assert isinstance(owner, PausableOwner)
    return owner.pause(seconds)


def lose_history(owner: SharedCacheOwner, database: str) -> None:
    supervisor = owner.streams._supervisors[database]
    supervisor_type = type(supervisor)
    original = supervisor_type._open_stream

    def unresumable(
        _instance: DatabaseStreamSupervisor,
        *,
        resume_token: Mapping[str, object] | None,  # noqa: ARG001 - Keep the patched method's keyword signature.
        use_start_after: bool,  # noqa: ARG001 - Keep the patched method's keyword signature.
    ) -> None:
        supervisor_type._open_stream = original  # type: ignore[method-assign]
        raise OperationFailure("history lost", code=CHANGE_STREAM_HISTORY_LOST_CODE)

    supervisor_type._open_stream = unresumable  # type: ignore[method-assign,assignment]
    stream = supervisor._stream
    assert stream is not None
    stream.close()


def hold_history(owner: SharedCacheOwner) -> None:
    database = owner.config.databases[0]
    supervisor = owner.streams._supervisors[database]
    supervisor_type = type(supervisor)
    original = supervisor_type._open_stream
    _HISTORY_READY.clear()

    def blocked_open(
        instance: DatabaseStreamSupervisor,
        *,
        resume_token: Mapping[str, object] | None,
        use_start_after: bool,
    ) -> None:
        _HISTORY_READY.wait()
        supervisor_type._open_stream = original  # type: ignore[method-assign]
        original(instance, resume_token=resume_token, use_start_after=use_start_after)

    supervisor_type._open_stream = blocked_open  # type: ignore[method-assign,assignment]
    lose_history(owner, database)


def fail_routing(owner: SharedCacheOwner) -> None:
    supervisor_type = type(owner.streams._supervisors[owner.config.databases[0]])
    recover = supervisor_type._recover_after_worker_failure
    route = sync_streams.route_change_event  # type: ignore[attr-defined]
    _HISTORY_READY.clear()

    def held_recovery(instance: DatabaseStreamSupervisor) -> None:
        _HISTORY_READY.wait()
        supervisor_type._recover_after_worker_failure = recover  # type: ignore[method-assign]
        recover(instance)

    def failing(*_args: object, **_kwargs: object) -> bool:
        sync_streams.route_change_event = route  # type: ignore[attr-defined]
        raise RuntimeError("injected routing failure")

    supervisor_type._recover_after_worker_failure = held_recovery  # type: ignore[method-assign,assignment]
    sync_streams.route_change_event = failing  # type: ignore[attr-defined]


def activation_pending(owner: SharedCacheOwner) -> bool:
    with owner._activation_lock:
        return any(state == "pending" for state, _since in owner._activation.values())


class _RacingShape:
    __slots__ = ("_action", "_value")

    def __init__(self, value: object, action: Callable[[], object]) -> None:
        self._value = value
        self._action: Callable[[], object] | None = action

    def __hash__(self) -> int:
        action, self._action = self._action, None
        if action is not None:
            action()
        return hash(self._value)

    def __ne__(self, other: object) -> bool:
        return other is not self


def race_next_admission(owner: SharedCacheOwner, race: str) -> None:
    original = SharedCacheOwner._admit

    def racing(
        instance: SharedCacheOwner,
        connection: _Connection,
        message: Message,
        now: NonNegativeFloat,
    ) -> None:
        SharedCacheOwner._admit = original  # type: ignore[method-assign]
        handle = instance._handles[cast("bytes", message["handle"])]
        namespace = handle.capture.namespace
        shape = handle.shape
        if race == "write":
            identity = decode_key(cast("bytes", handle.identity_key))
            handle.shape = _RacingShape(
                shape, lambda: owner.core.record_write(namespace, identity)
            )
            original(instance, connection, message, now)
            return
        original(instance, connection, message, now)
        half_entry = owner.config.max_entry_bytes // 2
        filler = {"filler": "x" * half_entry}
        for offset in range(owner.config.budget_bytes // half_entry + 1):
            capture = owner.core.begin_identity_admission(
                namespace, f"race-filler-{offset}"
            )
            owner.core.admit_identity(capture, shape, filler)

    SharedCacheOwner._admit = racing  # type: ignore[method-assign,assignment]


class _OwnerLagCapture:
    __slots__ = ("_capture", "_config", "_core")

    def __init__(self, core: LocalCacheCore, config: LagCaptureWindowConfig) -> None:
        self._core = core
        self._config = config
        self._capture = InvalidationLagCapture(core, config).__enter__()

    def restart(self) -> None:
        self.close()
        self._capture = InvalidationLagCapture(self._core, self._config).__enter__()

    def close(self) -> None:
        self._capture.__exit__(None, None, None)

    def snapshot(self, database: str) -> LagCaptureSnapshot:
        return self._capture.snapshot(database)


def _sample(
    owner: PausableOwner,
    proxy: FaultableProxy,
    lag: _OwnerLagCapture,
    commands: OwnerCommands,
) -> Message:
    database = owner.config.databases[0]
    telemetry = lag.snapshot(database)
    now = time.monotonic()
    return {
        **process_sample(),
        "monotonic": now,
        "observation": owner.observation(now),
        "database": owner.database_state(now),
        "captures": len(owner._handles),
        "commands": commands.snapshot(),
        "wire_sent": proxy.bytes_sent,
        "wire_received": proxy.bytes_received,
        "invalidations": telemetry.invalidations,
        "lag_windows": telemetry.lag_windows,
        "apply_readings": [asdict(reading) for reading in telemetry.apply_readings],
        "health": owner.streams.stream_health_snapshot(database).status.value,
        "activation_pending": activation_pending(owner),
    }


_CONTROL: dict[str, Callable[[SharedCacheOwner, FaultableProxy, Message], object]] = {
    "invalidate": lambda owner, _proxy, request: owner.core.record_write(
        NamespaceId(owner.config.databases[0], cast("str", request["collection"])),
        request["key"],
    ),
    "pause-server": lambda owner, _proxy, request: pause_owner(
        owner, cast("float", request["seconds"])
    ),
    "pause-watch": lambda _owner, proxy, _request: proxy.pause(),
    "resume-watch": lambda _owner, proxy, _request: proxy.resume(),
    "sever": lambda _owner, proxy, _request: proxy.sever(),
    "lose-history": lambda owner, _proxy, _request: lose_history(
        owner, owner.config.databases[0]
    ),
    "hold-history": lambda owner, _proxy, _request: hold_history(owner),
    "resume-history": lambda _owner, _proxy, _request: _HISTORY_READY.set(),
    "fail-routing": lambda owner, _proxy, _request: fail_routing(owner),
    "race-admission": lambda owner, _proxy, request: race_next_admission(
        owner, cast("str", request["race"])
    ),
}


def _control(
    owner: PausableOwner,
    proxy: FaultableProxy,
    lag: _OwnerLagCapture,
    commands: OwnerCommands,
    request: Message,
) -> Message:
    operation = cast("str", request["op"])
    if operation == "sample":
        return _sample(owner, proxy, lag, commands)
    if operation == "capture-lag":
        lag.restart()
        return {"ok": True}
    outcome = _CONTROL[operation](owner, proxy, request)
    if operation == "pause-server":
        return {"ok": True, "resumes_at": outcome}
    return {"ok": True}


class _ControlChannel:
    __slots__ = ("_commands", "_connection", "_lag", "_owner", "_proxy")

    def __init__(
        self,
        owner: PausableOwner,
        proxy: FaultableProxy,
        lag: _OwnerLagCapture,
        commands: OwnerCommands,
        connection: Connection,
    ) -> None:
        self._owner = owner
        self._proxy = proxy
        self._lag = lag
        self._commands = commands
        self._connection = connection

    def fileno(self) -> NonNegativeInt:
        return self._connection.fileno()

    def recv(self) -> Message | str:
        request: Message | str = self._connection.recv()
        if request != "close":
            # A startup sample must include all frames posted before workers
            # announced readiness, including the last unswept batch.
            self._owner._drain_admission_queues(
                tuple(self._owner._connections.values()), None
            )
            self._connection.send(
                _control(
                    self._owner,
                    self._proxy,
                    self._lag,
                    self._commands,
                    cast("Message", request),
                )
            )
        return request


def owner_main(
    config: OwnerConfig,
    control: Connection,
    lag_capture: LagCaptureWindowConfig = DEFAULT_LAG_CAPTURE_WINDOW_CONFIG,
) -> None:
    commands = OwnerCommands()
    monitoring.register(commands)
    with proxy_for(config.mongodb_uri) as proxy:
        owner = PausableOwner(
            replace(config, mongodb_uri=f"mongodb://127.0.0.1:{proxy.local_port}")
        )
        lag = _OwnerLagCapture(cast("LocalCacheCore", owner.stream_core), lag_capture)
        try:
            owner.bind()
            control.send({"kind": "ready", "pid": os.getpid(), **process_sample()})
            owner.serve(
                cast(
                    "Connection",
                    _ControlChannel(owner, proxy, lag, commands, control),
                )
            )
        except RuntimeError as error:
            control.send({"kind": "failure", "error": str(error)})
        finally:
            _HISTORY_READY.set()
            proxy.resume()
            owner.close()
            lag.close()
            try:
                control.send({"kind": "closed"})
            except BrokenPipeError:
                pass
            control.close()
