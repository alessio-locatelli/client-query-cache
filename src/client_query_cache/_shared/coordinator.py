from __future__ import annotations

import fcntl
import hmac
import os
import pathlib
import secrets
import selectors
import socket
import struct
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final, Literal, TextIO

from bson.int64 import Int64
from pymongo import MongoClient
from pymongo.monitoring import CommandListener

from client_query_cache._core.config import CacheConfig
from client_query_cache._core.errors import (
    CacheConfigurationError,
    StreamLifecycleError,
    UnsupportedCacheRequestError,
    require_telemetry,
)
from client_query_cache._core.find_reads import FindReadShape
from client_query_cache._core.keys import NamespaceId
from client_query_cache._core.selective_invalidation import database_policies
from client_query_cache._core.snapshots import BypassReason
from client_query_cache._core.stream_events import clear_database
from client_query_cache._shared.diagnostics import (
    SharedBypassReason,
    SharedStreamStatus,
)
from client_query_cache._shared.wire import (
    LENGTH_BYTES,
    PROTOCOL_VERSION,
    KeyCache,
    ProtocolError,
    ProtocolVersionError,
    decode_frame,
    decode_key,
    decode_queued_frame,
    encode_frame,
    frame_length,
)
from client_query_cache._shared_index import OwnerIndex, SharedOwnerCore
from client_query_cache._types import (
    BsonDict,
    MaxAwaitTimeMs,
    NonNegativeFloat,
    NonNegativeInt,
    PositiveFloat,
    PositiveInt,
)
from client_query_cache.synchronous._streams import ChangeStreamCoordinator

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from multiprocessing.connection import Connection

    from pymongo.monitoring import (
        CommandFailedEvent,
        CommandStartedEvent,
        CommandSucceededEvent,
    )

    from client_query_cache._core.find_reads import FindSource
    from client_query_cache._core.selective_invalidation import PolicyPair
    from client_query_cache._shared.shared_index import SharedIndexLimits
    from client_query_cache._shared_index import LocalCapture, SessionRing

type Message = dict[str, object]
type ActivationState = Literal["pending", "active", "failed"]

_RECEIVE_BYTES: Final = 262_144
_SWEEP_SECONDS: Final = 0.05
_ADMISSION_POLL_SECONDS: Final = 0.001
_ACTIVATION_RETRY_SECONDS: Final = 1.0
_KEY_CACHE_ENTRIES: Final = 1024
_HANDLE_ID: Final = struct.Struct("<QQ")
_METADATA_PROBE_TTL_SECONDS: Final = 30.0


@dataclass(frozen=True, slots=True)
class TransportLimits:
    rpc_deadline_seconds: PositiveFloat
    progress_expiry_seconds: PositiveFloat
    queued_bytes_per_connection: PositiveInt
    requests_per_connection: PositiveInt
    connections: PositiveInt
    captures: PositiveInt
    capture_seconds: PositiveFloat
    frame_overhead_bytes: PositiveInt


@dataclass(frozen=True, slots=True)
class OwnerConfig:
    socket_path: str
    capability: bytes = field(repr=False)
    mongodb_uri: str = field(repr=False)
    client_options: Mapping[str, object] = field(repr=False)
    databases: tuple[str, ...]
    budget_bytes: PositiveInt
    max_entry_bytes: PositiveInt
    max_await_time_ms: MaxAwaitTimeMs
    limits: TransportLimits
    shared_index: SharedIndexLimits
    enable_telemetry: bool = False
    invalidation: tuple[PolicyPair, ...] = ()

    @property
    def frame_limit(self) -> PositiveInt:
        return self.max_entry_bytes + self.limits.frame_overhead_bytes


class UpstreamProgress(CommandListener):
    def __init__(self, publish: Callable[[str, NonNegativeInt], None]) -> None:
        self.observed: dict[str, NonNegativeFloat] = {}
        self._lock = threading.Lock()
        self._publish = publish

    def started(self, event: CommandStartedEvent) -> None:
        pass

    def succeeded(self, event: CommandSucceededEvent) -> None:
        if event.command_name in {"getMore", "aggregate"}:
            with self._lock:
                now_ns = time.monotonic_ns()
                self._publish(event.database_name, now_ns)
                self.observed[event.database_name] = now_ns / 1e9

    def failed(self, event: CommandFailedEvent) -> None:
        pass


@dataclass(slots=True)
class _Handle:
    session: NonNegativeInt
    capture: LocalCapture
    database: str
    lease: NonNegativeInt
    expires: NonNegativeFloat
    shape: object = None
    find_source: FindSource | None = None
    identity_key: bytes | None = None
    shape_key: bytes = b""


def _drop_capture(capture: LocalCapture) -> None:
    capture.release()


@dataclass(slots=True)
class _Handover:
    index_descriptor: NonNegativeInt
    ring: SessionRing

    def close(self) -> None:
        os.close(self.index_descriptor)
        self.ring.close_descriptor()


@dataclass(slots=True)
class _Connection:
    sock: socket.socket
    inbox: bytearray = field(default_factory=bytearray)
    outbox: deque[memoryview] = field(default_factory=deque)
    queued: NonNegativeInt = 0
    replies: NonNegativeInt = 0
    session: NonNegativeInt | None = None
    handles: set[bytes] = field(default_factory=set)
    writable: bool = False
    closed: bool = False
    control: bool = False
    handover: _Handover | None = None
    ring: SessionRing | None = None


class SharedCacheOwner:
    __slots__ = (
        "_activation",
        "_activation_lock",
        "_admission_poll_until",
        "_connections",
        "_database_slots",
        "_expiry_ns",
        "_handles",
        "_index",
        "_keys",
        "_lease_epoch",
        "_lease_live",
        "_listener",
        "_lock_file",
        "_next_handle",
        "_next_session",
        "_rejected_connections",
        "_rings",
        "_selector",
        "_started",
        "client",
        "config",
        "core",
        "incarnation",
        "policies",
        "progress",
        "streams",
    )

    def __init__(self, config: OwnerConfig) -> None:
        self.config = config
        self._admission_poll_until: NonNegativeFloat = 0.0
        self.incarnation = Int64(secrets.randbits(63))
        self._rings: dict[NonNegativeInt, SessionRing] = {}
        self._database_slots = {
            database: slot for slot, database in enumerate(config.databases)
        }
        limits = config.shared_index
        self._expiry_ns = round(config.limits.progress_expiry_seconds * 1e9)
        self._index = OwnerIndex(
            limits.slots,
            limits.arena_bytes,
            len(config.databases),
            limits.namespaces,
            int(self.incarnation),
            self._expiry_ns,
        )
        self.progress = UpstreamProgress(self._publish_progress)
        self.client: MongoClient[BsonDict] = MongoClient(
            config.mongodb_uri,
            event_listeners=[self.progress],
            **config.client_options,  # type: ignore[arg-type]
        )
        policies = database_policies(config.invalidation)
        self.policies = policies
        self.core = SharedOwnerCore(
            CacheConfig(
                budget_bytes=config.budget_bytes,
                max_entry_bytes=config.max_entry_bytes,
                max_namespaces=limits.namespaces,
            ),
            self._index,
            list(config.databases),
            limits.namespaces,
            _METADATA_PROBE_TTL_SECONDS,
            count_evictions=config.enable_telemetry,
            invalidation=bool(policies),
        )
        self.streams = ChangeStreamCoordinator(
            self.client,
            self.core,
            invalidation=policies,
            max_await_time_ms=config.max_await_time_ms,
        )
        self._rejected_connections: NonNegativeInt = 0
        self._activation: dict[str, tuple[ActivationState, NonNegativeFloat]] = {}
        self._activation_lock = threading.Lock()
        self._lease_live: dict[str, bool] = {}
        self._lease_epoch: dict[str, NonNegativeInt] = {}
        self._handles: dict[bytes, _Handle] = {}
        self._keys = KeyCache(_KEY_CACHE_ENTRIES)
        self._next_handle = 1
        self._next_session = 1
        self._connections: dict[NonNegativeInt, _Connection] = {}
        self._selector = selectors.DefaultSelector()
        self._listener: socket.socket | None = None
        self._lock_file: TextIO | None = None
        self._started = time.monotonic() if config.enable_telemetry else 0.0

    def _publish_progress(self, database: str, now_ns: NonNegativeInt) -> None:
        try:
            previous = self.progress.observed[database]
        except KeyError:
            pass
        else:
            if now_ns - round(previous * 1e9) > self._expiry_ns:
                clear_database(self.core, database)
        self._index.set_progress(self._database_slots[database], now_ns)

    def bind(self) -> None:
        path = pathlib.Path(self.config.socket_path)
        lock = path.with_suffix(".lock").open("a", encoding="utf-8")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            lock.close()
            message = "another owner already holds this endpoint"
            raise RuntimeError(message) from error
        self._lock_file = lock
        path.unlink(missing_ok=True)
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listener.bind(str(path))
        path.chmod(0o600)
        listener.listen(self.config.limits.connections)
        listener.settimeout(0.0)
        self._listener = listener
        self._selector.register(listener, selectors.EVENT_READ, None)

    def lease_fresh(self, database: str, now: NonNegativeFloat) -> bool:
        try:
            observed = self.progress.observed[database]
        except KeyError:
            return False
        fresh = now - observed <= self.config.limits.progress_expiry_seconds
        try:
            live = self._lease_live[database]
        except KeyError:
            live = False
        if live and not fresh:
            self._lease_live[database] = False
            self._lease_epoch[database] = self._lease(database) + 1
        elif fresh and not live:
            self._lease_live[database] = True
        return fresh

    def _lease(self, database: str) -> NonNegativeInt:
        try:
            return self._lease_epoch[database]
        except KeyError:
            return 0

    def _activate(self, database: str, now: NonNegativeFloat) -> ActivationState:
        with self._activation_lock:
            try:
                state, since = self._activation[database]
            except KeyError:
                state, since = "failed", -_ACTIVATION_RETRY_SECONDS
            if state != "failed" or now - since < _ACTIVATION_RETRY_SECONDS:
                return state
            self._activation[database] = ("pending", now)
        threading.Thread(
            target=self._run_activation, args=(database, now), daemon=True
        ).start()
        return "pending"

    def _run_activation(self, database: str, attempted_at: NonNegativeFloat) -> None:
        try:
            supervisor = self.streams.activate_database(database)
        except StreamLifecycleError:
            supervisor = None
        with self._activation_lock:
            self._activation[database] = (
                ("active", attempted_at)
                if supervisor is not None
                else ("failed", time.monotonic())
            )

    def _gate(self, database: str, now: NonNegativeFloat) -> str | None:
        if database not in self.config.databases:
            return SharedBypassReason.DATABASE_NOT_AUTHORIZED.value
        if self._activate(database, now) != "active":
            return SharedBypassReason.STREAM_STARTING.value
        if not self.core.is_database_available(database):
            return SharedBypassReason.STREAM_UNAVAILABLE.value
        if not self.lease_fresh(database, now):
            return SharedBypassReason.PROGRESS_EXPIRED.value
        return None

    def _new_handle(
        self,
        connection: _Connection,
        capture: LocalCapture,
        now: NonNegativeFloat,
        *,
        shape: object = None,
        find_source: FindSource | None = None,
        identity_key: bytes | None = None,
        shape_key: bytes = b"",
    ) -> bytes | None:
        assert connection.session is not None
        if len(self._handles) >= self.config.limits.captures:
            _drop_capture(capture)
            return None
        handle = _HANDLE_ID.pack(self.incarnation, self._next_handle)
        self._next_handle += 1
        self._handles[handle] = _Handle(
            connection.session,
            capture,
            capture.namespace.database,
            self._lease(capture.namespace.database),
            now + self.config.limits.capture_seconds,
            shape,
            find_source,
            identity_key,
            shape_key,
        )
        connection.handles.add(handle)
        return handle

    def _release(self, handle_id: bytes) -> _Handle:
        handle = self._handles.pop(handle_id)
        _drop_capture(handle.capture)
        return handle

    def _sweep(self, now: NonNegativeFloat) -> None:
        expired = tuple(
            handle_id
            for handle_id, handle in self._handles.items()
            if handle.expires <= now
        )
        for handle_id in expired:
            handle = self._release(handle_id)
            for connection in self._connections.values():
                if connection.session == handle.session:
                    connection.handles.discard(handle_id)
        self._drain_rings()

    def _drain_rings(self) -> None:
        for ring in self._rings.values():
            self.core.touch(ring)
        self._drain_admissions()

    def _drain_admissions(self) -> None:
        # Rejection detaches a control peer and mutates the connection table.
        if self._drain_admission_queues(
            tuple(self._connections.values()),
            self.config.limits.requests_per_connection,
        ):
            self._admission_poll_until = time.monotonic() + _SWEEP_SECONDS

    def _drain_admission_queues(
        self,
        connections: tuple[_Connection, ...],
        max_frames: NonNegativeInt | None,
    ) -> bool:
        drained = False
        for connection in connections:
            ring = connection.ring
            if ring is None:
                continue
            try:
                frames = ring.drain_admissions(max_frames)
            except ValueError:
                self._reject(connection)
                continue
            if frames:
                drained = True
            for frame in frames:
                try:
                    message = decode_queued_frame(frame, self.config.frame_limit)
                    self._reply(connection, message, time.monotonic(), queued=True)
                except ProtocolError:
                    self._reject(connection)
                    break
        return drained

    def _epoch_reply(self, namespace: NamespaceId, epoch: object) -> Message | None:
        metadata = self.core.registered_namespace_metadata(namespace)
        if metadata is None:
            if self.core.can_register_namespace(namespace):
                return {"r": "refresh", "epoch": 0, "index_generation": 0}
            return {
                "r": "bypass",
                "reason": SharedBypassReason.NAMESPACE_CAPACITY.value,
            }
        current, index_generation = metadata
        if epoch != current:
            return {
                "r": "refresh",
                "epoch": current,
                "index_generation": index_generation,
            }
        return None

    def _handle_request(
        self,
        connection: _Connection,
        message: Message,
        now: NonNegativeFloat,
        *,
        queued: bool = False,
    ) -> Message | None:
        operation = message["op"]
        if connection.session is None:
            if operation != "hello":
                raise ProtocolError("attachment must authenticate first")
            return self._hello(connection, message)
        if connection.control and not (
            queued and operation == "admit-local" and message["id"] == 0
        ):
            raise ProtocolError("control connections carry no requests")
        match operation:
            case "admit-local":
                self._admit_local(message)
                return None
            case "admit":
                self._admit(connection, message, now)
                return None
            case "discard":
                handle_id = message["handle"]
                if isinstance(handle_id, bytes) and handle_id in connection.handles:
                    connection.handles.discard(handle_id)
                    self._release(handle_id)
                return None
            case "observe":
                require_telemetry(enabled=self.config.enable_telemetry)
                return {"r": "ok", **self.observation(now)}
        namespace = _namespace(message["ns"])
        if operation == "metadata-cancel":
            try:
                probe_token = message["probe_token"]
            except KeyError as error:
                raise ProtocolError("metadata probe token is invalid") from error
            if type(probe_token) is not int or probe_token < 0:
                raise ProtocolError("metadata probe token is invalid")
            self.core.cancel_namespace_metadata_probe(namespace, probe_token)
            return {"r": "ok"}
        reason = self._gate(namespace.database, now)
        if reason is not None:
            if operation == "metadata":
                try:
                    probe_token = message["probe_token"]
                except KeyError:
                    pass
                else:
                    if type(probe_token) is int and probe_token >= 0:
                        self.core.cancel_namespace_metadata_probe(
                            namespace, probe_token
                        )
            return {"r": "bypass", "reason": reason}
        match operation:
            case "metadata-probe":
                probe_token = self.core.begin_namespace_metadata_probe(namespace)
                if probe_token is None:
                    reason = (
                        SharedBypassReason.NAMESPACE_CAPACITY.value
                        if not self.core.can_register_namespace(namespace)
                        else BypassReason.METADATA_UNAVAILABLE.value
                    )
                    return {"r": "bypass", "reason": reason}
                return {"r": "probe", "probe_token": probe_token}
            case "metadata":
                try:
                    probe_token = message["probe_token"]
                except KeyError as error:
                    raise ProtocolError("metadata probe token is invalid") from error
                if type(probe_token) is not int or probe_token < 0:
                    raise ProtocolError("metadata probe token is invalid")
                generations = self.core.namespace_metadata_after_probe(
                    namespace, probe_token
                )
                if generations is None:
                    return {
                        "r": "bypass",
                        "reason": BypassReason.METADATA_UNAVAILABLE.value,
                    }
                epoch, index_generation, slot = generations
                assert slot is not None
                return {
                    "r": "ok",
                    "epoch": epoch,
                    "index_generation": index_generation,
                    "slot": slot,
                }
            case "select-identity":
                refresh = self._epoch_reply(namespace, message["epoch"])
                if refresh is not None:
                    return refresh
                identity_key = message["identity"]
                shape_key = message["shape"]
                identity = decode_key(identity_key)
                shape = self._keys.decode(shape_key)
                value = self.core.lookup_identity_encoded(namespace, identity, shape)
                if value is not None:
                    return {"r": "hit", "value": value}
                identity_capture = self.core.begin_identity_admission(
                    namespace, identity
                )
                assert isinstance(identity_key, bytes)
                assert isinstance(shape_key, bytes)
                return {
                    "r": "miss",
                    "handle": self._new_handle(
                        connection,
                        identity_capture,
                        now,
                        shape=shape,
                        identity_key=identity_key,
                        shape_key=shape_key,
                    ),
                }
            case "select-namespace":
                refresh = self._epoch_reply(namespace, message["epoch"])
                if refresh is not None:
                    return refresh
                shape_key = message["shape"]
                shape = self._keys.decode(shape_key)
                namespace_value = self.core.lookup_namespace_encoded(namespace, shape)
                if isinstance(namespace_value, bytes):
                    return {"r": "hit", "value": namespace_value}
                capture = self._capture(namespace, message)
                assert isinstance(shape_key, bytes)
                return {
                    "r": "miss",
                    "handle": self._new_handle(
                        connection, capture, now, shape=shape, shape_key=shape_key
                    ),
                }
            case "select-find":
                refresh = self._epoch_reply(namespace, message["epoch"])
                if refresh is not None:
                    return refresh
                limit = message["limit"]
                if not isinstance(limit, int) or isinstance(limit, bool):
                    raise ProtocolError("find limit must be an integer")
                shape = FindReadShape(self._keys.decode(message["family"]), limit)
                value = self.core.lookup_find_encoded(namespace, shape)
                if value is not None:
                    return {"r": "hit", "value": value}
                namespace_capture = self._capture(namespace, message)
                return {
                    "r": "miss",
                    "handle": self._new_handle(
                        connection,
                        namespace_capture,
                        now,
                        shape=shape.discriminator,
                        find_source=shape.source,
                        shape_key=self._keys.find(shape.family, limit)[1],
                    ),
                }
        raise ProtocolError("unknown operation")

    def _capture(self, namespace: NamespaceId, message: Message) -> LocalCapture:
        partition = None
        if "partition" in message:
            value = message["partition"]
            if not isinstance(value, bytes):
                raise ProtocolError("selective partition must be bytes")
            partition = value
        dependencies = None
        if "dependencies" in message:
            paths = message["dependencies"]
            if not isinstance(paths, list) or not all(
                isinstance(path, str) for path in paths
            ):
                raise ProtocolError("selective dependencies must be strings")
            dependencies = paths
        epoch = message["epoch"]
        assert isinstance(epoch, int)
        return self.core.capture_namespace_generation(
            namespace,
            partition=partition,
            dependencies=dependencies,
            expected_epoch=epoch,
        )

    def _hello(self, connection: _Connection, message: Message) -> Message:
        capability = message["capability"]
        if not isinstance(capability, bytes) or not hmac.compare_digest(
            capability, self.config.capability
        ):
            return {"r": "error", "reason": "unauthorized"}
        if (
            message["budget_bytes"] != self.config.budget_bytes
            or message["max_entry_bytes"] != self.config.max_entry_bytes
            or message["max_await_time_ms"] != self.config.max_await_time_ms
            or message["enable_telemetry"] is not self.config.enable_telemetry
        ):
            return {"r": "error", "reason": "configuration-mismatch"}
        try:
            control = message["role"] == "control"
        except KeyError:
            control = False
        connection.session = self._next_session
        self._next_session += 1
        if control:
            ring = self._index.session_ring(
                self.config.shared_index.ring_tokens,
                self.config.limits.queued_bytes_per_connection,
            )
            self._rings[connection.session] = ring
            connection.control = True
            connection.ring = ring
            connection.handover = _Handover(self._index.reader_descriptor(), ring)
        return {
            "r": "ok",
            "incarnation": self.incarnation,
            "session": connection.session,
            "databases": self.config.databases,
        }

    def _admit_local(self, message: Message) -> None:
        namespace = _namespace(message["ns"])
        value = message["value"]
        if not isinstance(value, bytes):
            raise ProtocolError("local admission value must be encoded bytes")
        slot = _capture_words(message["slot"], 2)
        with self.progress._lock:
            if self._gate(namespace.database, time.monotonic()) is not None:
                return
            if self.core.assigned_slot(namespace) != slot:
                return
            token = _capture_words(message["token"], 3)
            epoch = _capture_word(message["epoch"])
            incarnation = _capture_word(message["incarnation"])
            identity_key = message["identity"]
            shape_key = message["shape"]
            identity = decode_key(identity_key)  # pytriage: TR5 - Decode in order.
            shape = self._keys.decode(shape_key)
            assert isinstance(identity_key, bytes)
            assert isinstance(shape_key, bytes)
            self.core.admit_local(
                namespace,
                (slot[0], slot[1]),
                epoch,
                incarnation,
                (token[0], token[1], token[2]),
                identity,
                shape,
                value,
                identity_key,
                shape_key,
                round(self.config.limits.capture_seconds * 1e9),
            )

    def _admit(
        self, connection: _Connection, message: Message, now: NonNegativeFloat
    ) -> None:
        value = message["value"]
        if not isinstance(value, bytes):
            raise ProtocolError("admission value must be encoded bytes")
        handle_id = message["handle"]
        if not isinstance(handle_id, bytes) or handle_id not in connection.handles:
            return
        connection.handles.discard(handle_id)
        handle = self._handles.pop(handle_id)
        if (
            handle.expires <= now
            or self._gate(handle.database, now) is not None
            or handle.lease != self._lease(handle.database)
        ):
            _drop_capture(handle.capture)
            return
        if handle.identity_key is not None:
            self.core.admit_identity_published(
                handle.capture,
                handle.shape,
                value,
                handle.identity_key,
                handle.shape_key,
            )
        else:
            self.core.admit_namespace_published(
                handle.capture,
                handle.shape,
                value,
                handle.shape_key,
                find_source=handle.find_source,
            )

    def _stream_status(
        self, database: str, now: NonNegativeFloat
    ) -> SharedStreamStatus:
        with self._activation_lock:
            try:
                state, _since = self._activation[database]
            except KeyError:
                return SharedStreamStatus.NOT_STARTED
        if state == "pending":
            return SharedStreamStatus.STARTING
        if state == "failed":
            return SharedStreamStatus.STARTUP_FAILED
        if not self.core.is_database_available(database):
            return SharedStreamStatus.UNAVAILABLE
        if not self.lease_fresh(database, now):
            return SharedStreamStatus.PROGRESS_EXPIRED
        return SharedStreamStatus.HEALTHY

    def observation(self, now: NonNegativeFloat) -> Message:
        require_telemetry(enabled=self.config.enable_telemetry)
        used_bytes, evictions = self.core.usage()
        return {
            "incarnation": self.incarnation,
            "uptime_seconds": now - self._started,
            "cache_bytes": {"in_use": used_bytes, "limit": self.config.budget_bytes},
            "index_entries": {
                "in_use": self._index.published(),
                "limit": self.config.shared_index.slots,
            },
            "namespaces": {
                "in_use": sum(
                    len(self.core.namespaces_for_database(database))
                    for database in self.config.databases
                ),
                "limit": self.config.shared_index.namespaces,
            },
            "connections": {
                "in_use": len(self._connections),
                "limit": self.config.limits.connections,
            },
            "evictions": evictions,
            "rejected_connections": self._rejected_connections,
            "streams": {
                database: self._stream_status(database, now).value
                for database in self.config.databases
            },
        }

    def _accept(self) -> None:
        assert self._listener is not None
        while True:
            try:
                sock, _address = self._listener.accept()
            except BlockingIOError:
                return
            _pid, uid, _gid = struct.unpack(
                "3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
            )
            if uid != os.geteuid():
                sock.close()
                continue
            if len(self._connections) >= self.config.limits.connections:
                if self.config.enable_telemetry:
                    self._rejected_connections += 1
                sock.close()
                continue
            sock.settimeout(0.0)
            connection = _Connection(sock)
            self._connections[sock.fileno()] = connection
            self._selector.register(sock, selectors.EVENT_READ, connection)

    def detach(self, connection: _Connection) -> None:
        if connection.closed:
            return  # pragma: lax no cover (peer reset timing)
        connection.closed = True
        self._selector.unregister(connection.sock)
        for handle_id in connection.handles:
            self._release(handle_id)
        connection.handles.clear()
        connection.outbox.clear()
        if connection.handover is not None:
            connection.handover.close()
            connection.handover = None
        if connection.control and connection.session is not None:
            del self._rings[connection.session]
        descriptor = connection.sock.fileno()
        connection.sock.close()
        del self._connections[descriptor]

    def _enqueue(self, connection: _Connection, reply: Message) -> bool:
        frame = encode_frame(reply)
        connection.queued += len(frame)
        connection.replies += 1
        if (
            connection.queued > self.config.limits.queued_bytes_per_connection
            or connection.replies > self.config.limits.requests_per_connection
        ):
            self.detach(connection)
            return False
        connection.outbox.append(memoryview(frame))
        return True

    def _flush(self, connection: _Connection) -> bool:
        while connection.outbox:
            view = connection.outbox[0]
            try:
                sent = self._send(connection, view)
            except BlockingIOError:
                break
            except OSError:
                self.detach(connection)
                return False
            connection.queued -= sent
            if sent == len(view):
                connection.outbox.popleft()
                connection.replies -= 1
            else:
                connection.outbox[0] = view[sent:]
                break
        wants_write = bool(connection.outbox)
        if wants_write != connection.writable:
            connection.writable = wants_write
            self._selector.modify(
                connection.sock,
                selectors.EVENT_READ | (selectors.EVENT_WRITE if wants_write else 0),
                connection,
            )
        return True

    @staticmethod  # Avoid module-global lookup on every owner send.
    def _send(connection: _Connection, view: memoryview) -> NonNegativeInt:
        handover = connection.handover
        if handover is None:
            return connection.sock.send(view)
        sent = socket.send_fds(
            connection.sock,
            [view],
            [handover.index_descriptor, handover.ring.descriptor()],
        )
        connection.handover = None
        handover.close()
        return sent

    def _receive(self, connection: _Connection, now: NonNegativeFloat) -> None:
        try:
            chunk = connection.sock.recv(_RECEIVE_BYTES)
        except BlockingIOError:  # pragma: lax no cover (readiness race)
            return
        except OSError:  # pragma: lax no cover (peer reset timing)
            self.detach(connection)
            return
        if not chunk:
            self._drain_admission_queues((connection,), None)
            if not connection.closed:
                self.detach(connection)
            return
        connection.inbox += chunk
        try:
            messages = self._frames(connection)
        except ProtocolVersionError as error:
            self._reject_version(connection, error.message)
            return
        except ProtocolError:
            self._reject(connection)
            return
        for message in messages:
            try:
                reply = self._reply(connection, message, now)
            except ProtocolError:
                self._reject(connection)
                return
            if reply is None:
                continue
            if not self._enqueue(connection, reply):
                return
            if reply["r"] == "error":
                self._flush(connection)
                self.detach(connection)
                return
        self._flush(connection)

    def _frames(self, connection: _Connection) -> list[Message]:
        inbox = connection.inbox
        messages: list[Message] = []
        offset = 0
        while len(inbox) - offset >= LENGTH_BYTES:
            header = bytes(inbox[offset : offset + LENGTH_BYTES])
            end = offset + LENGTH_BYTES + frame_length(header, self.config.frame_limit)
            if len(inbox) < end:
                break
            with memoryview(inbox) as view:
                messages.append(decode_frame(view[offset + LENGTH_BYTES : end]))
            offset = end
        del inbox[:offset]
        return messages

    def _reply(
        self,
        connection: _Connection,
        message: Message,
        now: NonNegativeFloat,
        *,
        queued: bool = False,
    ) -> Message | None:
        try:
            request_id = message["id"]
            reply = self._handle_request(connection, message, now, queued=queued)
        except KeyError as error:
            raise ProtocolError("frame is missing a required field") from error
        except UnsupportedCacheRequestError as error:
            raise ProtocolError("frame carries an unsupported cache key") from error
        except CacheConfigurationError as error:
            reply = {"r": "error", "reason": str(error)}
        if reply is not None:
            reply["v"] = PROTOCOL_VERSION
            reply["id"] = request_id
        return reply

    def _reject(self, connection: _Connection) -> None:
        self.detach(connection)

    def _reject_version(self, connection: _Connection, message: Message) -> None:
        if connection.session is None:
            reply = _version_rejection(message)
            if reply is not None and self._enqueue(connection, reply):
                self._flush(connection)
        self._reject(connection)

    def serve(self, control: Connection) -> None:
        self._selector.register(control.fileno(), selectors.EVENT_READ, control)
        next_sweep = 0.0
        while True:
            polling_admissions = time.monotonic() < self._admission_poll_until
            events = self._selector.select(
                timeout=(
                    _ADMISSION_POLL_SECONDS if polling_admissions else _SWEEP_SECONDS
                )
            )
            started = time.monotonic()
            for key, mask in events:
                source = key.data
                if source is None:
                    self._accept()
                elif isinstance(source, _Connection):
                    if mask & selectors.EVENT_READ:
                        self._receive(source, started)
                    if mask & selectors.EVENT_WRITE and not source.closed:
                        self._flush(source)
                elif control.recv() == "close":
                    return
            if started >= next_sweep:
                self._sweep(started)
                next_sweep = started + _SWEEP_SECONDS
            elif polling_admissions:
                self._drain_admissions()

    def close(self) -> None:
        if self._listener is not None:
            self._selector.unregister(self._listener)
            self._listener.close()
            self._listener = None
            pathlib.Path(self.config.socket_path).unlink(missing_ok=True)
        for connection in tuple(self._connections.values()):
            self.detach(connection)
        try:
            self.streams.close()
        finally:
            try:
                self.core.close()
            finally:
                self.client.close()
                if self._lock_file is not None:
                    self._lock_file.close()


def _version_rejection(message: Message) -> Message | None:
    try:
        if message["op"] != "hello":
            return None
        request_id = message["id"]
    except KeyError:
        return None
    version = message["v"]
    return {
        "v": version,
        "id": request_id,
        "r": "error",
        "reason": (
            f"worker protocol version {version} differs from owner protocol "
            f"version {PROTOCOL_VERSION}"
        ),
    }


def _capture_word(value: object) -> NonNegativeInt:
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value < 2**63:
        raise ProtocolError("invalid local capture word")
    return value


def _capture_words(value: object, count: PositiveInt) -> tuple[NonNegativeInt, ...]:
    if not isinstance(value, list) or len(value) != count:
        raise ProtocolError("invalid local capture vector")
    return tuple(_capture_word(word) for word in value)


def _namespace(value: object) -> NamespaceId:
    if (
        not isinstance(value, list)
        or len(value) != 2
        or not all(isinstance(part, str) for part in value)
    ):
        raise ProtocolError("namespace must be a database/collection pair")
    return NamespaceId(value[0], value[1])
