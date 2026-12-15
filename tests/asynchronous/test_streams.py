from __future__ import annotations

import asyncio
import datetime as dt
import logging
import threading
import uuid
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, TypedDict, cast
from unittest.mock import Mock, call

import pytest
from bson.binary import UuidRepresentation
from bson.codec_options import CodecOptions
from pymongo.errors import (
    ConnectionFailure,
    NetworkTimeout,
    OperationFailure,
    ServerSelectionTimeoutError,
)

from client_query_cache import CacheConfig, StreamHealthStatus
from client_query_cache._core import stream_activation
from client_query_cache._core.entries import AdmissionOutcome
from client_query_cache._core.errors import StreamLifecycleError, StreamStartupError
from client_query_cache._core.keys import NamespaceId
from client_query_cache._core.stream_health import RetryBackoff, StreamHealth
from client_query_cache._shared_index import LocalCacheCore as CacheCore
from client_query_cache._types import (
    BsonDict,
    NonNegativeFloat,
    NonNegativeInt,
    PositiveFloat,
)
from client_query_cache.asynchronous._streams import (
    ChangeStreamCoordinator,
    DatabaseStreamSupervisor,
)
from tests.stream_fakes import (
    CURSOR_CLOSED,
    FAILING_MARKER,
    STALL_FAILURES,
    SUPPORTED_SERVER_VERSION,
    RecordingBackoff,
    availability_transitions,
    inject_routing_failure,
    worker_failures,
)
from tests.stream_fakes import AsyncScriptedDatabase as ScriptedDatabase
from tests.stream_fakes import AsyncScriptedStream as ScriptedStream
from tests.stream_fakes import as_async_database as as_database

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable

    from faker import Faker
    from pymongo.asynchronous.database import AsyncDatabase


class PausedCoordinator(TypedDict):
    coordinator: ChangeStreamCoordinator
    release: asyncio.Event
    activation: asyncio.Future[DatabaseStreamSupervisor | None]
    phase: NonNegativeInt  # Zero means initial startup; one means reconnect.


pytestmark = pytest.mark.unit

_FAST_BACKOFF = RetryBackoff(base_seconds=0.001, max_seconds=0.002)
_WALL_TIME = dt.datetime(2024, 1, 1, tzinfo=dt.UTC)


class _FixedDelayBackoff:
    __slots__ = ("_delay",)

    def __init__(self, delay: NonNegativeFloat) -> None:
        self._delay = delay

    def next_delay(self) -> NonNegativeFloat:
        return self._delay


def _long_backoff(delay: PositiveFloat = 5.0) -> RetryBackoff:
    return cast("RetryBackoff", _FixedDelayBackoff(delay))


class _BlockingCloseStream(ScriptedStream):
    __slots__ = ("close_started", "release_close")

    def __init__(self, events: list[object]) -> None:
        super().__init__(events)
        self.close_started = asyncio.Event()
        self.release_close = asyncio.Event()

    async def close(self) -> None:
        self.close_started.set()
        await self.release_close.wait()
        await super().close()


class _CloseRaisesStream(ScriptedStream):
    __slots__ = ("close_started",)

    def __init__(self, events: list[object]) -> None:
        super().__init__(events)
        self.close_started = asyncio.Event()

    async def close(self) -> None:
        self.close_started.set()
        raise ConnectionFailure("cursor close failed")


class _StreamStopsThenFails:
    __slots__ = ("_error", "_stop_event", "alive", "resume_token")

    def __init__(self, stop_event: asyncio.Event, error: Exception) -> None:
        self._stop_event = stop_event
        self._error = error
        self.alive = True
        self.resume_token: BsonDict | None = None

    async def try_next(self) -> BsonDict:
        self._stop_event.set()
        raise self._error

    async def close(self) -> None:
        pass


def _mock_cache(*, enable_telemetry: bool = False) -> Mock:
    cache = Mock()
    cache.enable_telemetry = enable_telemetry
    cache.namespaces_for_database.return_value = []
    return cache


def _is_healthy(supervisor: DatabaseStreamSupervisor) -> bool:
    return supervisor.healthy


def _insert_event(marker: str = "tok-1") -> BsonDict:
    return {
        "_id": {"tok": marker},
        "operationType": "insert",
        "ns": {"db": "db", "coll": "coll"},
        "documentKey": {"_id": "doc-1"},
        "wallTime": _WALL_TIME,
    }


def _attempt_admission(cache: CacheCore, database: str) -> AdmissionOutcome:
    namespace = NamespaceId(database, "coll")
    capture = cache.begin_identity_admission(namespace, "doc-1")
    return cache.admit_identity(capture, "full", {"v": "x"})


async def _wait_until(
    predicate: Callable[[], bool], *, timeout_seconds: PositiveFloat = 2.0
) -> None:
    async def _poll() -> None:
        while not predicate():  # noqa: ASYNC110 (generic predicate, no single Event)
            await asyncio.sleep(0.005)

    try:
        async with asyncio.timeout(timeout_seconds):
            await _poll()
    except TimeoutError:  # pragma: no cover (test timeout diagnostic)
        pytest.fail("condition was not met within the timeout")


@pytest.fixture
async def make_supervisor() -> AsyncIterator[Callable[..., DatabaseStreamSupervisor]]:
    supervisors: list[DatabaseStreamSupervisor] = []

    def _make(
        database: AsyncDatabase[Any],
        cache: CacheCore | Mock,
        **kwargs: Any,  # noqa: ANN401 - Forward heterogeneous supervisor constructor options.
    ) -> DatabaseStreamSupervisor:
        supervisor = DatabaseStreamSupervisor(database, cache, **kwargs)
        supervisors.append(supervisor)
        return supervisor

    yield _make
    for supervisor in supervisors:
        await supervisor.stop()


@pytest.fixture
async def make_coordinator() -> AsyncIterator[Callable[..., ChangeStreamCoordinator]]:
    coordinators: list[ChangeStreamCoordinator] = []

    def _make(
        client: Any,  # noqa: ANN401 - Accept scripted clients as well as PyMongo clients.
        cache: CacheCore | Mock,
    ) -> ChangeStreamCoordinator:
        coordinator = ChangeStreamCoordinator(client, cache)
        coordinators.append(coordinator)
        return coordinator

    yield _make
    for coordinator in coordinators:
        await coordinator.close()


@pytest.mark.parametrize(
    ("version_array", "script", "expected_watch_calls", "has_setup_hint"),
    [
        pytest.param([5, 0, 9], [], 0, False, id="server_below_minimum_version"),
        pytest.param(
            SUPPORTED_SERVER_VERSION,
            [OperationFailure("showExpandedEvents rejected")],
            1,
            False,
            id="server_rejects_expanded_events",
        ),
        pytest.param(
            SUPPORTED_SERVER_VERSION,
            [OperationFailure("standalone server", code=40573)],
            1,
            True,
            id="standalone-server",
        ),
        pytest.param(
            SUPPORTED_SERVER_VERSION,
            [OperationFailure("not authorized", code=13)],
            1,
            False,
            id="permission-denied",
        ),
        pytest.param(
            SUPPORTED_SERVER_VERSION,
            [ServerSelectionTimeoutError("connection refused")],
            1,
            False,
            id="server-unavailable",
        ),
    ],
)
async def test_start_fails_closed(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
    version_array: list[NonNegativeInt],
    script: list[object],
    expected_watch_calls: NonNegativeInt,
    has_setup_hint: bool,
) -> None:
    database = ScriptedDatabase("db", script, version_array=version_array)
    supervisor = make_supervisor(as_database(database), _mock_cache())

    with pytest.raises(StreamStartupError) as failure:
        await supervisor.start()

    assert failure.value.__cause__ is (script[0] if script else None)
    assert ("replica set or sharded cluster" in str(failure.value)) is has_setup_hint
    assert ("installation/#local-mongodb" in str(failure.value)) is has_setup_hint
    assert len(database.watch_calls) == expected_watch_calls
    assert supervisor.healthy is False


async def test_start_fails_closed_when_server_info_itself_fails(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    database = ScriptedDatabase("db", [])

    async def failing_server_info() -> BsonDict:  # noqa: RUF029 - Satisfy the awaited callback interface.
        raise ConnectionFailure("no primary available")

    database.client = SimpleNamespace(server_info=failing_server_info)
    supervisor = make_supervisor(as_database(database), _mock_cache())

    with pytest.raises(StreamStartupError):
        await supervisor.start()

    assert supervisor.healthy is False


@pytest.mark.parametrize(
    "close_error",
    [
        pytest.param(None, id="close-succeeds"),
        pytest.param(ConnectionFailure("cursor close failed"), id="close-fails"),
    ],
)
async def test_start_raises_and_closes_the_stream_when_stop_races_it(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
    close_error: Exception | None,
) -> None:
    stream = ScriptedStream([], close_error=close_error)
    database = ScriptedDatabase("db", [stream])
    supervisor = make_supervisor(as_database(database), _mock_cache())

    async def before_watch(_index: NonNegativeInt) -> None:  # noqa: RUF029 - Satisfy the awaited callback interface.
        supervisor._stop_event.set()

    database._before_watch = before_watch

    with pytest.raises(StreamLifecycleError):
        await supervisor.start()

    assert stream.closed is True
    assert supervisor.healthy is False


async def test_concurrent_starts_let_only_one_caller_publish_a_worker(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    database = ScriptedDatabase("db", [ScriptedStream([])])
    supervisor = make_supervisor(as_database(database), _mock_cache())
    caller_count = 5

    async def run_start() -> str:
        try:
            await supervisor.start()
        except StreamLifecycleError:
            return "rejected"
        return "started"

    outcomes = await asyncio.gather(*(run_start() for _ in range(caller_count)))

    assert outcomes.count("started") == 1
    assert outcomes.count("rejected") == caller_count - 1
    assert len(database.watch_calls) == 1


@pytest.mark.parametrize("standalone", [False, True], ids=["old-server", "standalone"])
async def test_activate_database_bypasses_when_startup_is_unsupported(
    make_coordinator: Callable[..., ChangeStreamCoordinator],
    caplog: pytest.LogCaptureFixture,
    standalone: bool,
) -> None:
    database = ScriptedDatabase(
        "db",
        [OperationFailure("standalone server", code=40573)] if standalone else [],
        version_array=SUPPORTED_SERVER_VERSION if standalone else [5, 0, 9],
    )
    client = Mock()
    client.__getitem__ = Mock(return_value=as_database(database))
    cache = CacheCore(CacheConfig(enable_telemetry=True))
    coordinator = make_coordinator(client, cache)

    assert await coordinator.activate_database("db") is None

    assert "will bypass the cache" in caplog.text
    assert ("installation/#local-mongodb" in caplog.text) is standalone
    assert _attempt_admission(cache, "db") is AdmissionOutcome.DECLINED_UNAVAILABLE
    assert (
        coordinator.stream_health_snapshot("db").status
        is StreamHealthStatus.STARTUP_FAILED
    )
    assert coordinator._supervisors == {}


async def test_coordinator_rejects_activation_after_close(
    make_coordinator: Callable[..., ChangeStreamCoordinator],
) -> None:
    databases = {"first": ScriptedDatabase("first", [ScriptedStream([])])}
    client = Mock()
    client.__getitem__ = Mock(side_effect=databases.__getitem__)
    coordinator = make_coordinator(client, _mock_cache())
    await coordinator.activate_database("first")
    await coordinator.close()

    with pytest.raises(StreamLifecycleError):
        await coordinator.activate_database("first")


@pytest.mark.parametrize("enable_telemetry", [False, True], ids=["disabled", "enabled"])
async def test_start_becomes_healthy_and_routes_events(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
    *,
    enable_telemetry: bool,
) -> None:
    cache = _mock_cache(enable_telemetry=enable_telemetry)
    event = _insert_event()
    if not enable_telemetry:
        event.pop("wallTime")
        for method in (
            "record_stream_poll",
            "record_logical_event_bytes",
            "record_invalidation_applied",
            "reset_stream_cost_statistics",
        ):
            getattr(cache, method).side_effect = AssertionError(
                "disabled stream collected telemetry"
            )
    stream = ScriptedStream([event])
    database = ScriptedDatabase("db", [stream])
    supervisor = make_supervisor(as_database(database), cache)

    await supervisor.start()
    assert _is_healthy(supervisor) is True
    await _wait_until(lambda: cache.record_write.called)
    cache.record_write.assert_called_once_with(NamespaceId("db", "coll"), "doc-1")

    await supervisor.stop()

    assert _is_healthy(supervisor) is False
    assert stream.closed is True


async def test_stop_cancels_the_background_task_and_closes_the_stream(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    stream = ScriptedStream([])
    database = ScriptedDatabase("db", [stream])
    supervisor = make_supervisor(as_database(database), _mock_cache())

    await supervisor.start()
    task = supervisor._task
    assert task is not None
    assert not task.done()

    await supervisor.stop()

    assert task.done()
    assert task.cancelled()
    assert stream.closed is True


async def test_reconnects_using_the_saved_resume_token(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    stream1 = ScriptedStream([_insert_event("tok-1"), OperationFailure("blip", code=1)])
    database = ScriptedDatabase("db", [stream1, ScriptedStream([])])
    supervisor = make_supervisor(
        as_database(database), _mock_cache(), backoff=_FAST_BACKOFF
    )
    watch_calls_after_reconnect = 2

    await supervisor.start()
    await _wait_until(lambda: len(database.watch_calls) == watch_calls_after_reconnect)
    assert database.watch_calls[1]["resume_after"] == {"tok": "tok-1"}
    assert "start_after" not in database.watch_calls[1]
    await _wait_until(lambda: supervisor.healthy)
    await _wait_until(lambda: stream1.closed)


@pytest.mark.parametrize(("failure", "stalled"), STALL_FAILURES)
async def test_a_poll_that_misses_its_deadline_reopens_a_cleared_stream(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
    caplog: pytest.LogCaptureFixture,
    failure: Exception,
    *,
    stalled: bool,
) -> None:
    caplog.set_level(logging.WARNING, logger=_STREAMS_LOGGER)
    cache = _mock_cache()
    database = ScriptedDatabase(
        "db",
        [ScriptedStream([_insert_event("tok-1"), failure]), ScriptedStream([])],
    )
    supervisor = make_supervisor(as_database(database), cache, backoff=_FAST_BACKOFF)
    watch_calls_after_reconnect = 2

    await supervisor.start()
    await _wait_until(lambda: len(database.watch_calls) == watch_calls_after_reconnect)
    await _wait_until(lambda: supervisor.healthy)

    transitions = availability_transitions(cache)
    assert transitions[transitions.index("available") :] == [
        "available",
        "unavailable",
        *(["clear"] if stalled else []),
        "available",
    ]
    assert ("resume_after" in database.watch_calls[1]) is not stalled
    warnings = [
        record
        for record in caplog.records
        if record.name == _STREAMS_LOGGER and record.levelno == logging.WARNING
    ]
    assert [record.__dict__["database"] for record in warnings] == (
        ["db"] if stalled else []
    )


@pytest.mark.parametrize(("failure", "stalled"), STALL_FAILURES)
async def test_a_stalled_poll_discards_entries_and_fences_spanning_admissions(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
    failure: Exception,
    faker: Faker,
    *,
    stalled: bool,
) -> None:
    cache = CacheCore()
    interrupted = _GatedStream([_insert_event("tok-1"), failure])
    database = ScriptedDatabase("db", [interrupted, ScriptedStream([])])
    supervisor = make_supervisor(as_database(database), cache, backoff=_FAST_BACKOFF)
    await supervisor.start()
    namespace = NamespaceId("db", "coll")
    primed_identity, spanning_identity = faker.uuid4(), faker.uuid4()
    primed = cache.begin_identity_admission(namespace, primed_identity)
    cache.admit_identity(primed, "full", {"v": faker.word()})
    spanning = cache.begin_identity_admission(namespace, spanning_identity)
    watch_calls_after_reconnect = 2

    interrupted.release.set()
    await _wait_until(lambda: len(database.watch_calls) == watch_calls_after_reconnect)
    await _wait_until(lambda: supervisor.healthy)

    assert cache.lookup_identity(namespace, primed_identity, "full").hit is not stalled
    assert cache.admit_identity(spanning, "full", {"v": faker.word()}) is (
        AdmissionOutcome.DECLINED_UNAVAILABLE
    )


async def test_empty_polls_continue_one_counted_iteration_call(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    cache = CacheCore(CacheConfig(enable_telemetry=True))
    namespace = NamespaceId("db", "coll")
    primed = cache.begin_identity_admission(namespace, "doc-1")
    cache.admit_identity(primed, "full", {"v": "primed"})
    database = ScriptedDatabase("db", [ScriptedStream([None, None, _insert_event()])])
    supervisor = make_supervisor(as_database(database), cache)
    iteration_calls = 2

    await supervisor.start()
    await _wait_until(lambda: cache.stream_cost_snapshot("db").invalidations == 1)
    await supervisor.stop()

    assert cache.lookup_identity(namespace, "doc-1", "full").hit is False
    assert cache.stream_cost_snapshot("db").stream_polls == iteration_calls


async def test_retries_with_backoff_after_a_transient_reopen_failure(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    stream1 = ScriptedStream([OperationFailure("blip", code=1)])
    database = ScriptedDatabase(
        "db",
        [stream1, OperationFailure("still down", code=1), ScriptedStream([])],
    )
    supervisor = make_supervisor(
        as_database(database), _mock_cache(), backoff=_FAST_BACKOFF
    )
    watch_calls_after_recovery = 3

    await supervisor.start()
    await _wait_until(lambda: len(database.watch_calls) == watch_calls_after_recovery)
    await _wait_until(lambda: supervisor.healthy)


_STREAMS_MODULE = "client_query_cache.asynchronous._streams"
_STREAMS_LOGGER = "client_query_cache.asynchronous.streams"


class _GatedStream(ScriptedStream):
    __slots__ = ("release",)

    def __init__(self, events: list[object]) -> None:
        super().__init__(events)
        self.release = asyncio.Event()

    async def try_next(self) -> BsonDict | None:
        await self.release.wait()
        return await super().try_next()


@pytest.fixture
def routing_failure(monkeypatch: pytest.MonkeyPatch) -> RuntimeError:
    return inject_routing_failure(monkeypatch, _STREAMS_MODULE)


@pytest.mark.parametrize("enable_telemetry", [False, True], ids=["disabled", "enabled"])
async def test_a_worker_failure_fences_resident_entries_until_a_cleared_stream_reopens(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
    routing_failure: RuntimeError,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    *,
    enable_telemetry: bool,
) -> None:
    caplog.set_level(logging.ERROR, logger=_STREAMS_LOGGER)
    recovery_reached = asyncio.Event()
    release_recovery = asyncio.Event()
    sleep = DatabaseStreamSupervisor._interruptible_sleep

    async def held_sleep(
        instance: DatabaseStreamSupervisor, delay: NonNegativeFloat
    ) -> bool:
        recovery_reached.set()
        await release_recovery.wait()
        return await sleep(instance, delay)

    monkeypatch.setattr(DatabaseStreamSupervisor, "_interruptible_sleep", held_sleep)
    failing = _GatedStream([_insert_event(f"{FAILING_MARKER}-1")])
    database = ScriptedDatabase("db", [failing, ScriptedStream([])])
    other = ScriptedDatabase("other", [ScriptedStream([])])
    cache = CacheCore(CacheConfig(enable_telemetry=enable_telemetry))
    supervisor = make_supervisor(as_database(database), cache, backoff=_FAST_BACKOFF)
    other_supervisor = make_supervisor(as_database(other), cache)
    await supervisor.start()
    await other_supervisor.start()
    namespace = NamespaceId("db", "coll")
    primed = cache.begin_identity_admission(namespace, "doc-1")
    cache.admit_identity(primed, "full", {"v": "primed"})
    assert cache.lookup_identity(namespace, "doc-1", "full").hit
    during_outage = cache.begin_identity_admission(namespace, "doc-2")
    after_recovery = cache.begin_identity_admission(namespace, "doc-3")

    failing.release.set()
    async with asyncio.timeout(2):
        await recovery_reached.wait()

    assert supervisor.health_status() is StreamHealthStatus.RECONNECTING
    assert cache.is_database_available("db") is False
    if enable_telemetry:
        assert cache.snapshot().entry_count == 1
    assert cache.lookup_identity(namespace, "doc-1", "full").hit is False
    assert cache.admit_identity(during_outage, "full", {"v": "stale"}) is (
        AdmissionOutcome.DECLINED_UNAVAILABLE
    )
    assert other_supervisor.healthy
    assert cache.is_database_available("other")
    assert worker_failures(caplog, _STREAMS_LOGGER) == [routing_failure]
    [record] = caplog.records
    assert record.__dict__["database"] == "db"
    assert "'db'" in record.getMessage()

    release_recovery.set()
    await _wait_until(lambda: supervisor.healthy)

    assert failing.closed
    assert "resume_after" not in database.watch_calls[1]
    assert "start_after" not in database.watch_calls[1]
    assert cache.lookup_identity(namespace, "doc-1", "full").hit is False
    assert cache.admit_identity(after_recovery, "full", {"v": "stale"}) is (
        AdmissionOutcome.DECLINED_UNAVAILABLE
    )
    assert _attempt_admission(cache, "db") is AdmissionOutcome.ADMITTED


@pytest.mark.parametrize(
    ("script", "fail_clear", "expected_attempts"),
    [
        pytest.param(
            [
                ScriptedStream([_insert_event(f"{FAILING_MARKER}-1")]),
                TypeError("injected reopen failure"),
                ScriptedStream([]),
            ],
            False,
            [0, 1],
            id="reopen-fails",
        ),
        pytest.param(
            [
                ScriptedStream([_insert_event(f"{FAILING_MARKER}-1")]),
                ScriptedStream([]),
            ],
            True,
            [0, 1],
            id="clear-fails",
        ),
        pytest.param(
            [
                ScriptedStream([_insert_event(f"{FAILING_MARKER}-1")]),
                ScriptedStream([_insert_event(f"{FAILING_MARKER}-2")]),
                ScriptedStream([]),
            ],
            False,
            [0, 1],
            id="events-keep-failing",
        ),
        pytest.param(
            [
                ScriptedStream([_insert_event(f"{FAILING_MARKER}-1")]),
                ScriptedStream([_insert_event(), _insert_event(f"{FAILING_MARKER}-2")]),
                ScriptedStream([]),
            ],
            False,
            [0, 0],
            id="processed-event-resets",
        ),
    ],
)
@pytest.mark.usefixtures("routing_failure")
async def test_every_worker_recovery_attempt_backs_off(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
    monkeypatch: pytest.MonkeyPatch,
    script: list[object],
    fail_clear: bool,
    expected_attempts: list[NonNegativeInt],
) -> None:
    clear = DatabaseStreamSupervisor._clear_namespaces_for_database
    clears: list[DatabaseStreamSupervisor] = []

    def clear_failing_on_first_recovery(instance: DatabaseStreamSupervisor) -> None:
        clears.append(instance)
        if fail_clear and len(clears) == 2:
            raise TypeError("injected clear failure")
        clear(instance)

    monkeypatch.setattr(
        DatabaseStreamSupervisor,
        "_clear_namespaces_for_database",
        clear_failing_on_first_recovery,
    )
    backoff = RecordingBackoff(base_seconds=0.001, max_seconds=1.0)
    database = ScriptedDatabase("db", script)
    supervisor = make_supervisor(as_database(database), CacheCore(), backoff=backoff)

    await supervisor.start()
    await _wait_until(
        lambda: len(database.watch_calls) == len(script) and supervisor.healthy
    )

    assert backoff.attempts == expected_attempts
    assert supervisor._task is not None
    assert not supervisor._task.done()


async def test_stopping_during_worker_failure_recovery_stays_closed(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
    routing_failure: RuntimeError,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger=_STREAMS_LOGGER)
    cache = CacheCore()
    stream = ScriptedStream([_insert_event(f"{FAILING_MARKER}-1")])
    database = ScriptedDatabase("db", [stream])
    supervisor = make_supervisor(as_database(database), cache, backoff=_long_backoff())
    await supervisor.start()
    await _wait_until(
        lambda: supervisor.health_status() is StreamHealthStatus.RECONNECTING
    )

    await supervisor.stop()
    await supervisor.stop()

    assert supervisor.health_status() is StreamHealthStatus.CLOSED
    assert cache.is_database_available("db") is False
    assert stream.closed
    assert len(database.watch_calls) == 1
    assert supervisor._task is not None
    assert supervisor._task.cancelled()
    assert worker_failures(caplog, _STREAMS_LOGGER) == [routing_failure]
    assert len(caplog.records) == 1


@pytest.mark.parametrize("started", [False, True], ids=["before-first-run", "running"])
async def test_an_unrequested_worker_cancellation_withdraws_availability_on_exit(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
    caplog: pytest.LogCaptureFixture,
    *,
    started: bool,
) -> None:
    caplog.set_level(logging.WARNING, logger=_STREAMS_LOGGER)
    cache = _mock_cache()
    stream = ScriptedStream([])
    transitions: list[tuple[bool, bool]] = []

    async def cancel_before_first_run(_index: NonNegativeInt) -> None:  # noqa: RUF029 - Satisfy the awaited callback interface.
        if not started:
            asyncio.get_running_loop().call_soon(lambda: worker().cancel())

    supervisor = make_supervisor(
        as_database(
            ScriptedDatabase("db", [stream], before_watch=cancel_before_first_run)
        ),
        cache,
    )

    def worker() -> asyncio.Task[None]:
        assert supervisor._task is not None
        return supervisor._task

    def record_transition(_database: str, *, available: bool) -> None:
        transitions.append(
            (available, supervisor._task is not None and supervisor._task.done())
        )

    cache.set_database_available.side_effect = record_transition
    await supervisor.start()
    if started:
        assert supervisor.healthy
        worker().cancel()
    await _wait_until(lambda: supervisor.health_status() is StreamHealthStatus.CLOSED)
    await supervisor.stop()

    assert worker().cancelled()
    if started:
        withdrawal = transitions[transitions.index((True, False)) + 1]
        assert withdrawal == (False, False)
    else:
        assert all(not available for available, _done in transitions)
    assert stream.closed
    [record] = caplog.records
    assert record.levelno == logging.WARNING
    assert record.exc_info is None
    assert record.__dict__["database"] == "db"


async def test_stop_closes_the_stream_of_a_failed_worker_task(
    routing_failure: RuntimeError,
) -> None:
    cache = _mock_cache()
    stream = ScriptedStream([_insert_event(f"{FAILING_MARKER}-1")])
    supervisor = DatabaseStreamSupervisor(
        as_database(ScriptedDatabase("db", [stream])), cache
    )
    transition_failure = RuntimeError("injected availability failure")
    pending_failures = [transition_failure]
    became_available = False

    def fail_first_withdrawal(_database: str, *, available: bool) -> None:
        nonlocal became_available
        if available:
            became_available = True
        elif became_available and pending_failures:
            raise pending_failures.pop()

    cache.set_database_available.side_effect = fail_first_withdrawal
    await supervisor.start()
    await _wait_until(lambda: supervisor._task is not None and supervisor._task.done())

    for _ in range(2):
        with pytest.raises(RuntimeError) as failure:
            await supervisor.stop()
        assert failure.value is transition_failure

    assert stream.closed
    assert supervisor.health_status() is StreamHealthStatus.CLOSED
    assert failure.value.__context__ is routing_failure


async def test_a_stop_racing_a_successful_reopen_does_not_report_healthy(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    stream1 = ScriptedStream([OperationFailure("blip", code=1)])
    database = ScriptedDatabase("db", [stream1, ScriptedStream([])])
    supervisor = make_supervisor(
        as_database(database), _mock_cache(), backoff=_FAST_BACKOFF
    )

    async def before_watch(index: NonNegativeInt) -> None:  # noqa: RUF029 - Satisfy the awaited callback interface.
        if index == 1:
            supervisor._stop_event.set()

    database._before_watch = before_watch
    watch_calls_after_reopen = 2

    await supervisor.start()
    await _wait_until(lambda: len(database.watch_calls) == watch_calls_after_reopen)
    assert supervisor._task is not None
    await supervisor._task

    assert supervisor.healthy is False


def test_stop_prevents_recovery_from_restoring_cache_eligibility(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    cache = CacheCore()
    supervisor = make_supervisor(as_database(ScriptedDatabase("db", [])), cache)
    supervisor._stop_event.set()

    supervisor._set_health(StreamHealth.HEALTHY)

    assert supervisor.healthy is False
    assert _attempt_admission(cache, "db") is AdmissionOutcome.DECLINED_UNAVAILABLE


async def test_stop_interrupts_an_in_progress_backoff_wait(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    entered_backoff = asyncio.Event()

    async def before_watch(index: NonNegativeInt) -> None:  # noqa: RUF029 - Satisfy the awaited callback interface.
        if index == 1:
            entered_backoff.set()

    stream1 = ScriptedStream([OperationFailure("blip", code=1)])
    database = ScriptedDatabase(
        "db",
        [stream1, OperationFailure("still down", code=1)],
        before_watch=before_watch,
    )
    supervisor = make_supervisor(
        as_database(database), _mock_cache(), backoff=_long_backoff()
    )

    await supervisor.start()
    await _wait_until(entered_backoff.is_set)
    supervisor._stop_event.set()

    await _wait_until(lambda: supervisor._task is not None and supervisor._task.done())
    assert supervisor._task is not None
    assert not supervisor._task.cancelled()
    watch_calls_before_stop = 2
    assert len(database.watch_calls) == watch_calls_before_stop


async def test_stop_event_set_during_an_unresumable_clear_exits_the_retry_loop(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    stream1 = ScriptedStream([OperationFailure("blip", code=1)])
    database = ScriptedDatabase(
        "db", [stream1, OperationFailure("history lost", code=286)]
    )
    supervisor = make_supervisor(
        as_database(database), _mock_cache(), backoff=_FAST_BACKOFF
    )

    async def before_watch(index: NonNegativeInt) -> None:  # noqa: RUF029 - Satisfy the awaited callback interface.
        if index == 1:
            supervisor._stop_event.set()

    database._before_watch = before_watch
    watch_calls_before_stop = 2

    await supervisor.start()
    await _wait_until(lambda: len(database.watch_calls) == watch_calls_before_stop)


@pytest.mark.parametrize(
    "failure",
    [
        pytest.param(OperationFailure("blip", code=1), id="resumable-error"),
        pytest.param(NetworkTimeout("no poll response"), id="poll-timeout"),
    ],
)
async def test_handle_stream_failure_is_a_no_op_once_stop_was_already_requested(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
    caplog: pytest.LogCaptureFixture,
    failure: Exception,
) -> None:
    caplog.set_level(logging.WARNING, logger=_STREAMS_LOGGER)
    database = ScriptedDatabase("db", [])
    supervisor = make_supervisor(
        as_database(database), _mock_cache(), backoff=_FAST_BACKOFF
    )
    database._script.append(_StreamStopsThenFails(supervisor._stop_event, failure))

    await supervisor.start()
    await _wait_until(supervisor._stop_event.is_set)

    assert len(database.watch_calls) == 1
    assert caplog.records == []


async def test_start_raises_when_called_more_than_once(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    database = ScriptedDatabase("db", [ScriptedStream([])])
    supervisor = make_supervisor(as_database(database), _mock_cache())

    await supervisor.start()
    with pytest.raises(StreamLifecycleError):
        await supervisor.start()


@pytest.mark.parametrize(
    "close_error",
    [
        pytest.param(None, id="close-succeeds"),
        pytest.param(ConnectionFailure("cursor close failed"), id="close-fails"),
    ],
)
async def test_unexpected_stream_closure_triggers_reconnect(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
    close_error: Exception | None,
) -> None:
    stream1 = ScriptedStream([CURSOR_CLOSED], close_error=close_error)
    database = ScriptedDatabase("db", [stream1, ScriptedStream([])])
    supervisor = make_supervisor(
        as_database(database), _mock_cache(), backoff=_FAST_BACKOFF
    )
    watch_calls_after_recovery = 2

    await supervisor.start()
    await _wait_until(lambda: len(database.watch_calls) == watch_calls_after_recovery)
    await _wait_until(lambda: supervisor.healthy)


async def test_stream_poll_is_counted_when_the_cursor_closes(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    cache = CacheCore(CacheConfig(enable_telemetry=True))
    stream1 = ScriptedStream([CURSOR_CLOSED])
    database = ScriptedDatabase("db", [stream1, ScriptedStream([])])
    supervisor = make_supervisor(as_database(database), cache, backoff=_FAST_BACKOFF)

    await supervisor.start()
    await _wait_until(lambda: cache.stream_cost_snapshot("db").stream_polls >= 1)


async def test_stream_survives_events_with_non_default_codec_values(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    cache = CacheCore(CacheConfig(enable_telemetry=True))
    event = {
        "operationType": "insert",
        "ns": {"db": "db", "coll": "coll"},
        "documentKey": {"_id": uuid.uuid4()},
        "wallTime": _WALL_TIME,
    }
    database = ScriptedDatabase("db", [ScriptedStream([event]), ScriptedStream([])])
    database.codec_options = CodecOptions(
        uuid_representation=UuidRepresentation.STANDARD
    )
    supervisor = make_supervisor(as_database(database), cache, backoff=_FAST_BACKOFF)

    await supervisor.start()
    await _wait_until(lambda: cache.stream_cost_snapshot("db").logical_event_bytes > 0)
    assert supervisor.healthy


class _Unencodable:
    __slots__ = ()


@pytest.mark.parametrize(
    "unencodable_value",
    [
        pytest.param(_Unencodable(), id="unsupported-type"),
        pytest.param("\udc80", id="lone-surrogate-from-surrogateescape-decoding"),
    ],
)
async def test_invalidation_survives_unencodable_logical_bytes(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
    unencodable_value: object,
) -> None:
    cache = CacheCore(CacheConfig(enable_telemetry=True))
    namespace = NamespaceId("db", "coll")
    capture = cache.begin_identity_admission(namespace, "doc-1")
    cache.admit_identity(capture, "full", {"v": 1})
    event = {
        "operationType": "insert",
        "ns": {"db": "db", "coll": "coll"},
        "documentKey": {"_id": "doc-1", "unencodable": unencodable_value},
        "wallTime": _WALL_TIME,
    }
    database = ScriptedDatabase("db", [ScriptedStream([event]), ScriptedStream([])])
    supervisor = make_supervisor(as_database(database), cache, backoff=_FAST_BACKOFF)

    await supervisor.start()
    await _wait_until(lambda: cache.stream_cost_snapshot("db").invalidations >= 1)
    assert supervisor.healthy
    assert cache.lookup_identity(namespace, "doc-1", "full").hit is False
    assert cache.stream_cost_snapshot("db").logical_event_bytes == 0


def test_clearing_namespaces_keeps_stream_counters_and_discards_lag() -> None:
    cache = CacheCore(CacheConfig(enable_telemetry=True))
    cache.record_stream_poll("db")
    cache.record_invalidation_applied("db", 1.0)
    database = ScriptedDatabase("db", [ScriptedStream([])])
    supervisor = DatabaseStreamSupervisor(
        as_database(database), cache, backoff=_FAST_BACKOFF
    )

    supervisor._clear_namespaces_for_database()

    snapshot = cache.stream_cost_snapshot("db")
    assert snapshot.stream_polls == 1
    assert snapshot.invalidations == 1
    assert cache.invalidation_lag_samples("db") == ()


async def test_clears_the_cache_when_reconnecting_without_a_resume_token(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    cache = _mock_cache()
    stream1 = ScriptedStream([OperationFailure("blip before any event", code=1)])
    database = ScriptedDatabase("db", [stream1, ScriptedStream([])])
    supervisor = make_supervisor(as_database(database), cache, backoff=_FAST_BACKOFF)
    watch_calls_after_reconnect = 2

    await supervisor.start()
    await _wait_until(lambda: len(database.watch_calls) == watch_calls_after_reconnect)
    calls_to_clear = 2
    assert cache.clear_database.call_args_list == [call("db")] * calls_to_clear
    assert "resume_after" not in database.watch_calls[1]
    assert "start_after" not in database.watch_calls[1]
    await _wait_until(lambda: supervisor.healthy)


async def test_clears_known_namespaces_when_resume_history_is_lost(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    cache = _mock_cache()
    stream1 = ScriptedStream([_insert_event("tok-1"), OperationFailure("blip", code=1)])
    database = ScriptedDatabase(
        "db",
        [stream1, OperationFailure("history lost", code=286), ScriptedStream([])],
    )
    supervisor = make_supervisor(as_database(database), cache, backoff=_FAST_BACKOFF)
    watch_calls_after_recovery = 3

    await supervisor.start()
    await _wait_until(lambda: len(database.watch_calls) == watch_calls_after_recovery)
    calls_to_clear = 2
    assert cache.clear_database.call_args_list == [call("db")] * calls_to_clear
    assert "resume_after" not in database.watch_calls[2]
    assert "start_after" not in database.watch_calls[2]
    await _wait_until(lambda: supervisor.healthy)


@pytest.mark.parametrize(
    "invalidate_event",
    [
        pytest.param(
            {
                "_id": {"tok": "drop"},
                "operationType": "dropDatabase",
                "wallTime": _WALL_TIME,
            },
            id="drop_database",
        ),
        pytest.param(
            {
                "_id": {"tok": "inv"},
                "operationType": "invalidate",
                "wallTime": _WALL_TIME,
            },
            id="invalidate",
        ),
    ],
)
async def test_reopens_with_start_after_following_a_database_invalidation_event(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
    invalidate_event: BsonDict,
) -> None:
    cache = _mock_cache()
    cache.namespaces_for_database.return_value = [NamespaceId("db", "coll")]
    stream1 = ScriptedStream([_insert_event("tok-1"), invalidate_event])
    database = ScriptedDatabase("db", [stream1, ScriptedStream([])])
    supervisor = make_supervisor(as_database(database), cache, backoff=_FAST_BACKOFF)
    watch_calls_after_reopen = 2

    await supervisor.start()
    await _wait_until(lambda: len(database.watch_calls) == watch_calls_after_reopen)
    assert database.watch_calls[1]["start_after"] == invalidate_event["_id"]
    assert "resume_after" not in database.watch_calls[1]
    cache.clear_database.assert_called_once_with("db")
    cache.drop_namespace.assert_called_once_with(NamespaceId("db", "coll"))
    await _wait_until(lambda: supervisor.healthy)


def test_unhealthy_transition_disables_cache_before_publishing_health(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cache = CacheCore()
    supervisor = make_supervisor(as_database(ScriptedDatabase("db", [])), cache)
    supervisor._set_health(StreamHealth.HEALTHY)
    availability_published = threading.Event()
    release_health_publication = threading.Event()
    original_set_database_available = CacheCore.set_database_available

    def delayed_set_database_available(
        self: CacheCore, database: str, *, available: bool
    ) -> None:
        original_set_database_available(self, database, available=available)
        if not available:
            availability_published.set()
            release_health_publication.wait(timeout=2)

    monkeypatch.setattr(
        CacheCore, "set_database_available", delayed_set_database_available
    )
    transition_thread = threading.Thread(
        target=supervisor._set_health, args=(StreamHealth.RECONNECTING,)
    )

    transition_thread.start()
    assert availability_published.wait(timeout=2)
    health_during_cache_transition: list[bool] = []
    health_during_cache_transition.append(supervisor.healthy)
    outcome = _attempt_admission(cache, "db")
    release_health_publication.set()
    transition_thread.join(timeout=2)
    supervisor._set_health(StreamHealth.HEALTHY)

    assert not transition_thread.is_alive()
    assert health_during_cache_transition == [True]
    assert outcome is AdmissionOutcome.DECLINED_UNAVAILABLE
    assert supervisor.healthy is True


async def test_coordinator_starts_one_independent_stream_per_active_database(
    make_coordinator: Callable[..., ChangeStreamCoordinator],
) -> None:
    databases = {
        "first": ScriptedDatabase("first", [ScriptedStream([])]),
        "second": ScriptedDatabase("second", [ScriptedStream([])]),
    }
    client = Mock()
    client.__getitem__ = Mock(side_effect=databases.__getitem__)
    coordinator = make_coordinator(client, _mock_cache(enable_telemetry=True))

    first = await coordinator.activate_database("first")
    second = await coordinator.activate_database("second")
    same_first = await coordinator.activate_database("first")

    assert first is not None
    assert second is not None
    assert first is not second
    assert first is same_first
    assert (
        coordinator.stream_health_snapshot("first").status is StreamHealthStatus.HEALTHY
    )
    assert _is_healthy(first) is True
    assert _is_healthy(second) is True

    await coordinator.close()

    assert (
        coordinator.stream_health_snapshot("first").status is StreamHealthStatus.CLOSED
    )
    assert (
        coordinator.stream_health_snapshot("untouched").status
        is StreamHealthStatus.CLOSED
    )
    assert _is_healthy(first) is False
    assert _is_healthy(second) is False


async def test_cache_use_is_bypassed_until_start_completes(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    release = asyncio.Event()

    async def before_watch(_index: NonNegativeInt) -> None:
        await release.wait()

    database = ScriptedDatabase("db", [ScriptedStream([])], before_watch=before_watch)
    cache = CacheCore()
    supervisor = make_supervisor(as_database(database), cache)

    assert _attempt_admission(cache, "db") is AdmissionOutcome.DECLINED_UNAVAILABLE

    task = asyncio.ensure_future(supervisor.start())
    await _wait_until(lambda: len(database.watch_calls) == 1)
    assert _attempt_admission(cache, "db") is AdmissionOutcome.DECLINED_UNAVAILABLE

    release.set()
    await task

    assert _attempt_admission(cache, "db") is AdmissionOutcome.ADMITTED


async def test_cache_use_is_bypassed_while_reconnecting_and_restored_once_healthy(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    release = asyncio.Event()
    reached_second_watch = asyncio.Event()

    async def before_watch(index: NonNegativeInt) -> None:
        if index == 1:
            reached_second_watch.set()
            await release.wait()

    stream1 = ScriptedStream([_insert_event(), OperationFailure("blip", code=1)])
    database = ScriptedDatabase(
        "db", [stream1, ScriptedStream([])], before_watch=before_watch
    )
    cache = CacheCore()
    supervisor = make_supervisor(as_database(database), cache, backoff=_FAST_BACKOFF)

    await supervisor.start()
    await _wait_until(reached_second_watch.is_set)
    assert supervisor.healthy is False
    assert _attempt_admission(cache, "db") is AdmissionOutcome.DECLINED_UNAVAILABLE

    release.set()
    await _wait_until(lambda: supervisor.healthy)

    assert _attempt_admission(cache, "db") is AdmissionOutcome.ADMITTED


async def test_cache_use_is_bypassed_after_stop(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    cache = CacheCore()
    database = ScriptedDatabase("db", [ScriptedStream([])])
    supervisor = make_supervisor(as_database(database), cache)

    await supervisor.start()
    assert _attempt_admission(cache, "db") is AdmissionOutcome.ADMITTED

    await supervisor.stop()

    assert _attempt_admission(cache, "db") is AdmissionOutcome.DECLINED_UNAVAILABLE


async def test_cache_use_is_bypassed_while_stop_waits_for_stream_cleanup(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    cache = CacheCore()
    stream = _BlockingCloseStream([])
    supervisor = make_supervisor(as_database(ScriptedDatabase("db", [stream])), cache)
    await supervisor.start()
    stop_task = asyncio.create_task(supervisor.stop())

    await stream.close_started.wait()
    outcome = _attempt_admission(cache, "db")
    stream.release_close.set()
    await stop_task

    assert outcome is AdmissionOutcome.DECLINED_UNAVAILABLE


async def test_stop_continues_when_stream_close_raises(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    stream = _CloseRaisesStream([])
    supervisor = make_supervisor(
        as_database(ScriptedDatabase("db", [stream])), CacheCore()
    )
    await supervisor.start()

    await supervisor.stop()

    assert stream.close_started.is_set()
    assert supervisor.healthy is False


async def test_cache_use_stays_bypassed_when_startup_fails(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    cache = CacheCore()
    database = ScriptedDatabase("db", [ConnectionFailure("down")])
    supervisor = make_supervisor(as_database(database), cache)

    with pytest.raises(StreamStartupError):
        await supervisor.start()

    assert _attempt_admission(cache, "db") is AdmissionOutcome.DECLINED_UNAVAILABLE


async def test_start_closes_and_fails_when_cancelled_while_connecting(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    entered_server_info = asyncio.Event()
    block = asyncio.Event()

    async def hanging_server_info() -> BsonDict:
        entered_server_info.set()
        await block.wait()
        raise AssertionError(  # pragma: no cover (unreachable after cancellation)
            "server_info unexpectedly resumed after cancellation"
        )

    database = ScriptedDatabase("db", [ScriptedStream([])])
    database.client = SimpleNamespace(server_info=hanging_server_info)
    supervisor = make_supervisor(as_database(database), _mock_cache())

    task = asyncio.ensure_future(supervisor.start())
    await _wait_until(entered_server_info.is_set)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert supervisor.healthy is False
    assert len(database.watch_calls) == 0


async def test_start_stops_its_worker_when_cancelled_after_launching_it(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    cache = CacheCore()
    stream = ScriptedStream([])
    starting: list[asyncio.Future[None]] = []

    async def cancel_after_launch(_index: NonNegativeInt) -> None:  # noqa: RUF029 - Satisfy the awaited callback interface.
        asyncio.get_running_loop().call_soon(starting[0].cancel)

    supervisor = make_supervisor(
        as_database(ScriptedDatabase("db", [stream], before_watch=cancel_after_launch)),
        cache,
    )
    starting.append(asyncio.ensure_future(supervisor.start()))

    with pytest.raises(asyncio.CancelledError):
        await starting[0]

    assert supervisor._task is not None
    assert supervisor._task.done()
    assert stream.closed
    assert supervisor.health_status() is StreamHealthStatus.CLOSED
    assert cache.is_database_available("db") is False


async def test_a_fresh_start_clears_cache_state_left_over_from_before_it_existed(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    cache = CacheCore()
    namespace = NamespaceId("db", "coll")
    capture = cache.begin_identity_admission(namespace, "doc-1")
    cache.admit_identity(capture, "full", {"v": "stale"})
    assert cache.lookup_identity(namespace, "doc-1", "full").hit

    database = ScriptedDatabase("db", [ScriptedStream([])])
    supervisor = make_supervisor(as_database(database), cache)

    await supervisor.start()
    await _wait_until(lambda: supervisor.healthy)

    assert cache.lookup_identity(namespace, "doc-1", "full").hit is False


async def test_coordinator_health_replaces_startup_failure_on_retry(
    make_coordinator: Callable[..., ChangeStreamCoordinator],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = Mock(return_value=10.0)
    monkeypatch.setattr(stream_activation, "monotonic", clock)
    database = ScriptedDatabase(
        "db", [ConnectionFailure("startup unavailable"), ScriptedStream([])]
    )
    client = Mock()
    client.__getitem__ = Mock(return_value=as_database(database))
    coordinator = make_coordinator(
        client, CacheCore(CacheConfig(enable_telemetry=True))
    )
    assert (
        coordinator.stream_health_snapshot("db").status
        is StreamHealthStatus.NOT_STARTED
    )
    assert database.watch_calls == []
    assert await coordinator.activate_database("db") is None
    assert (
        coordinator.stream_health_snapshot("db").status
        is StreamHealthStatus.STARTUP_FAILED
    )
    assert await coordinator.activate_database("db") is None
    assert len(database.watch_calls) == 1
    clock.return_value = coordinator._activations["db"].retry.deadline
    assert await coordinator.activate_database("db") is not None
    assert coordinator._activations == {}
    assert coordinator.stream_health_snapshot("db").status is StreamHealthStatus.HEALTHY
    assert len(database.watch_calls) == 2


@pytest.fixture(params=[0, 1], ids=["startup", "reconnect"])
async def paused_coordinator(
    request: pytest.FixtureRequest,
    make_coordinator: Callable[..., ChangeStreamCoordinator],
) -> AsyncIterator[PausedCoordinator]:
    release = asyncio.Event()
    entered = asyncio.Event()

    async def before_watch(index: NonNegativeInt) -> None:
        if index == request.param:
            entered.set()
            await release.wait()

    script: list[object] = (
        [ScriptedStream([])]
        if request.param == 0
        else [ScriptedStream([ConnectionFailure("reconnect")]), ScriptedStream([])]
    )
    database = ScriptedDatabase("db", script, before_watch=before_watch)
    client = Mock()
    client.__getitem__ = Mock(return_value=as_database(database))
    coordinator = make_coordinator(
        client, CacheCore(CacheConfig(enable_telemetry=True))
    )
    activation = asyncio.ensure_future(coordinator.activate_database("db"))
    await asyncio.wait_for(entered.wait(), timeout=5)
    yield PausedCoordinator(
        coordinator=coordinator,
        release=release,
        activation=activation,
        phase=request.param,
    )
    release.set()
    try:
        await activation
    except asyncio.CancelledError:
        pass


async def test_coordinator_health_inspection_during_io_does_not_deadlock(
    paused_coordinator: PausedCoordinator,
) -> None:
    coordinator = paused_coordinator["coordinator"]
    release = paused_coordinator["release"]
    activation = paused_coordinator["activation"]
    phase = paused_coordinator["phase"]
    expected = (
        StreamHealthStatus.CONNECTING if phase == 0 else StreamHealthStatus.RECONNECTING
    )
    assert coordinator.stream_health_snapshot("db").status is expected
    assert (
        coordinator.stream_health_snapshot("untouched").status
        is StreamHealthStatus.NOT_STARTED
    )
    release.set()
    assert await activation is not None
    await _wait_until(
        lambda: (
            coordinator.stream_health_snapshot("db").status
            is StreamHealthStatus.HEALTHY
        )
    )


@pytest.mark.parametrize(
    "paused_coordinator", [0], indirect=True, ids=["cancel-startup"]
)
async def test_cancelled_activation_keeps_failed_startup_inspectable(
    paused_coordinator: PausedCoordinator,
) -> None:
    activation = paused_coordinator["activation"]
    activation.cancel()
    with pytest.raises(asyncio.CancelledError):
        await activation
    assert (
        paused_coordinator["coordinator"].stream_health_snapshot("db").status
        is StreamHealthStatus.STARTUP_FAILED
    )
