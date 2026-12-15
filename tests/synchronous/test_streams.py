from __future__ import annotations

import datetime as dt
import logging
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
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
from client_query_cache.synchronous._streams import (
    ChangeStreamCoordinator,
    DatabaseStreamSupervisor,
)
from tests.stream_fakes import (
    CURSOR_CLOSED,
    FAILING_MARKER,
    STALL_FAILURES,
    SUPPORTED_SERVER_VERSION,
    RecordingBackoff,
    ScriptedDatabase,
    ScriptedStream,
    as_database,
    availability_transitions,
    inject_routing_failure,
    worker_failures,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from concurrent.futures import Future

    from faker import Faker
    from pymongo.synchronous.database import Database


class PausedCoordinator(TypedDict):
    coordinator: ChangeStreamCoordinator
    release: threading.Event
    activation: Future[DatabaseStreamSupervisor | None]
    executor: ThreadPoolExecutor
    streams: tuple[ScriptedStream, ...]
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
        self.close_started = threading.Event()
        self.release_close = threading.Event()

    def close(self) -> None:
        self.close_started.set()
        self.release_close.wait(timeout=2)
        super().close()


class _CloseRaisesStream:
    __slots__ = ("alive", "close_started", "release_next", "resume_token")

    def __init__(self) -> None:
        self.alive = True
        self.close_started = threading.Event()
        self.release_next = threading.Event()
        self.resume_token: BsonDict | None = None

    def try_next(self) -> None:
        self.release_next.wait(timeout=2)

    def close(self) -> None:
        self.close_started.set()
        raise ConnectionFailure("cursor close failed")


class _StreamStopsThenFails:
    __slots__ = ("_error", "_stop_event", "alive", "resume_token")

    def __init__(self, stop_event: threading.Event, error: Exception) -> None:
        self._stop_event = stop_event
        self._error = error
        self.alive = True
        self.resume_token: BsonDict | None = None

    def try_next(self) -> BsonDict:
        self._stop_event.set()
        raise self._error

    def close(self) -> None:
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


def _wait_until(predicate: Callable[[], bool], *, timeout: PositiveFloat = 2.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.005)
    pytest.fail(  # pragma: no cover (test timeout diagnostic)
        "condition was not met within the timeout"
    )


@pytest.fixture
def make_supervisor() -> Iterator[Callable[..., DatabaseStreamSupervisor]]:
    supervisors: list[DatabaseStreamSupervisor] = []

    def _make(
        database: Database[Any],
        cache: CacheCore | Mock,
        **kwargs: Any,  # noqa: ANN401 - Forward heterogeneous supervisor constructor options.
    ) -> DatabaseStreamSupervisor:
        supervisor = DatabaseStreamSupervisor(database, cache, **kwargs)
        supervisors.append(supervisor)
        return supervisor

    yield _make
    for supervisor in supervisors:
        supervisor.stop()


@pytest.fixture
def make_coordinator() -> Iterator[Callable[..., ChangeStreamCoordinator]]:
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
        coordinator.close()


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
def test_start_fails_closed(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
    version_array: list[NonNegativeInt],
    script: list[object],
    expected_watch_calls: NonNegativeInt,
    has_setup_hint: bool,
) -> None:
    database = ScriptedDatabase("db", script, version_array=version_array)
    supervisor = make_supervisor(as_database(database), _mock_cache())

    with pytest.raises(StreamStartupError) as failure:
        supervisor.start()

    assert failure.value.__cause__ is (script[0] if script else None)
    assert ("replica set or sharded cluster" in str(failure.value)) is has_setup_hint
    assert ("installation/#local-mongodb" in str(failure.value)) is has_setup_hint
    assert len(database.watch_calls) == expected_watch_calls
    assert supervisor.healthy is False


def test_start_fails_closed_when_server_info_itself_fails(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    database = ScriptedDatabase("db", [])

    def failing_server_info() -> BsonDict:
        raise ConnectionFailure("no primary available")

    database.client = SimpleNamespace(server_info=failing_server_info)
    supervisor = make_supervisor(as_database(database), _mock_cache())

    with pytest.raises(StreamStartupError):
        supervisor.start()

    assert supervisor.healthy is False


@pytest.mark.parametrize(
    "close_error",
    [
        pytest.param(None, id="close-succeeds"),
        pytest.param(ConnectionFailure("cursor close failed"), id="close-fails"),
    ],
)
def test_start_raises_and_closes_the_stream_when_stop_races_it(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
    close_error: Exception | None,
) -> None:
    stream = ScriptedStream([], close_error=close_error)
    database = ScriptedDatabase("db", [stream])
    supervisor = make_supervisor(as_database(database), _mock_cache())

    def before_watch(_index: NonNegativeInt) -> None:
        supervisor._stop_event.set()

    database._before_watch = before_watch

    with pytest.raises(StreamLifecycleError):
        supervisor.start()

    assert stream.closed is True
    assert supervisor.healthy is False


def test_concurrent_start_and_stop_never_crash_or_leave_healthy(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    iterations = 50

    for _ in range(iterations):
        database = ScriptedDatabase("db", [ScriptedStream([])])
        supervisor = make_supervisor(as_database(database), _mock_cache())

        with ThreadPoolExecutor(max_workers=2) as executor:
            start = executor.submit(supervisor.start)
            stop = executor.submit(supervisor.stop)

        assert stop.exception() is None
        assert start.exception() is None or isinstance(
            start.exception(), StreamLifecycleError
        )
        assert supervisor.healthy is False


def test_concurrent_starts_let_only_one_caller_publish_a_worker(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    database = ScriptedDatabase("db", [ScriptedStream([])])
    supervisor = make_supervisor(as_database(database), _mock_cache())
    outcomes: list[str] = []
    outcomes_lock = threading.Lock()
    caller_count = 5

    def run_start() -> None:
        try:
            supervisor.start()
        except StreamLifecycleError:
            with outcomes_lock:
                outcomes.append("rejected")
        else:
            with outcomes_lock:
                outcomes.append("started")

    threads = [threading.Thread(target=run_start) for _ in range(caller_count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert outcomes.count("started") == 1
    assert outcomes.count("rejected") == caller_count - 1
    assert len(database.watch_calls) == 1


def test_coordinator_rejects_activation_after_close(
    make_coordinator: Callable[..., ChangeStreamCoordinator],
) -> None:
    databases = {"first": ScriptedDatabase("first", [ScriptedStream([])])}
    client = Mock()
    client.__getitem__ = Mock(side_effect=databases.__getitem__)
    coordinator = make_coordinator(client, _mock_cache())
    coordinator.activate_database("first")
    coordinator.close()

    with pytest.raises(StreamLifecycleError):
        coordinator.activate_database("first")


@pytest.mark.parametrize("enable_telemetry", [False, True], ids=["disabled", "enabled"])
def test_start_becomes_healthy_and_routes_events(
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

    supervisor.start()
    assert _is_healthy(supervisor) is True
    _wait_until(lambda: cache.record_write.called)
    cache.record_write.assert_called_once_with(NamespaceId("db", "coll"), "doc-1")

    supervisor.stop()

    assert _is_healthy(supervisor) is False
    assert stream.closed is True


def test_reconnects_using_the_saved_resume_token(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    stream1 = ScriptedStream([_insert_event("tok-1"), OperationFailure("blip", code=1)])
    database = ScriptedDatabase("db", [stream1, ScriptedStream([])])
    supervisor = make_supervisor(
        as_database(database), _mock_cache(), backoff=_FAST_BACKOFF
    )
    watch_calls_after_reconnect = 2

    supervisor.start()
    _wait_until(lambda: len(database.watch_calls) == watch_calls_after_reconnect)
    assert database.watch_calls[1]["resume_after"] == {"tok": "tok-1"}
    assert "start_after" not in database.watch_calls[1]
    _wait_until(lambda: supervisor.healthy)
    _wait_until(lambda: stream1.closed)


@pytest.mark.parametrize(("failure", "stalled"), STALL_FAILURES)
def test_a_poll_that_misses_its_deadline_reopens_a_cleared_stream(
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

    supervisor.start()
    _wait_until(lambda: len(database.watch_calls) == watch_calls_after_reconnect)
    _wait_until(lambda: supervisor.healthy)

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
def test_a_stalled_poll_discards_entries_and_fences_spanning_admissions(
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
    supervisor.start()
    namespace = NamespaceId("db", "coll")
    primed_identity, spanning_identity = faker.uuid4(), faker.uuid4()
    primed = cache.begin_identity_admission(namespace, primed_identity)
    cache.admit_identity(primed, "full", {"v": faker.word()})
    spanning = cache.begin_identity_admission(namespace, spanning_identity)
    watch_calls_after_reconnect = 2

    interrupted.release.set()
    _wait_until(lambda: len(database.watch_calls) == watch_calls_after_reconnect)
    _wait_until(lambda: supervisor.healthy)

    assert cache.lookup_identity(namespace, primed_identity, "full").hit is not stalled
    assert cache.admit_identity(spanning, "full", {"v": faker.word()}) is (
        AdmissionOutcome.DECLINED_UNAVAILABLE
    )


def test_empty_polls_continue_one_counted_iteration_call(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    cache = CacheCore(CacheConfig(enable_telemetry=True))
    namespace = NamespaceId("db", "coll")
    primed = cache.begin_identity_admission(namespace, "doc-1")
    cache.admit_identity(primed, "full", {"v": "primed"})
    database = ScriptedDatabase("db", [ScriptedStream([None, None, _insert_event()])])
    supervisor = make_supervisor(as_database(database), cache)
    iteration_calls = 2

    supervisor.start()
    _wait_until(lambda: cache.stream_cost_snapshot("db").invalidations == 1)
    supervisor.stop()

    assert cache.lookup_identity(namespace, "doc-1", "full").hit is False
    assert cache.stream_cost_snapshot("db").stream_polls == iteration_calls


def test_retries_with_backoff_after_a_transient_reopen_failure(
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

    supervisor.start()
    _wait_until(lambda: len(database.watch_calls) == watch_calls_after_recovery)
    _wait_until(lambda: supervisor.healthy)


_STREAMS_MODULE = "client_query_cache.synchronous._streams"
_STREAMS_LOGGER = "client_query_cache.synchronous.streams"


class _GatedStream(ScriptedStream):
    __slots__ = ("release",)

    def __init__(self, events: list[object]) -> None:
        super().__init__(events)
        self.release = threading.Event()

    def try_next(self) -> BsonDict | None:
        self.release.wait(timeout=2)
        return super().try_next()


class _GatedBackoff:
    __slots__ = ("reached", "release")

    def __init__(self) -> None:
        self.reached = threading.Event()
        self.release = threading.Event()

    def next_delay(self) -> NonNegativeFloat:
        self.reached.set()
        self.release.wait(timeout=2)
        return 0.0

    def reset(self) -> None:
        pass


@pytest.fixture
def routing_failure(monkeypatch: pytest.MonkeyPatch) -> RuntimeError:
    return inject_routing_failure(monkeypatch, _STREAMS_MODULE)


@pytest.mark.parametrize("enable_telemetry", [False, True], ids=["disabled", "enabled"])
def test_a_worker_failure_fences_resident_entries_until_a_cleared_stream_reopens(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
    routing_failure: RuntimeError,
    caplog: pytest.LogCaptureFixture,
    *,
    enable_telemetry: bool,
) -> None:
    caplog.set_level(logging.ERROR, logger=_STREAMS_LOGGER)
    failing = _GatedStream([_insert_event(f"{FAILING_MARKER}-1")])
    database = ScriptedDatabase("db", [failing, ScriptedStream([])])
    other = ScriptedDatabase("other", [ScriptedStream([])])
    cache = CacheCore(CacheConfig(enable_telemetry=enable_telemetry))
    backoff = _GatedBackoff()
    supervisor = make_supervisor(
        as_database(database), cache, backoff=cast("RetryBackoff", backoff)
    )
    other_supervisor = make_supervisor(as_database(other), cache)
    supervisor.start()
    other_supervisor.start()
    namespace = NamespaceId("db", "coll")
    primed = cache.begin_identity_admission(namespace, "doc-1")
    cache.admit_identity(primed, "full", {"v": "primed"})
    assert cache.lookup_identity(namespace, "doc-1", "full").hit
    during_outage = cache.begin_identity_admission(namespace, "doc-2")
    after_recovery = cache.begin_identity_admission(namespace, "doc-3")

    failing.release.set()
    assert backoff.reached.wait(timeout=2)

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

    backoff.release.set()
    _wait_until(lambda: supervisor.healthy)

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
def test_every_worker_recovery_attempt_backs_off(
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

    supervisor.start()
    _wait_until(lambda: len(database.watch_calls) == len(script) and supervisor.healthy)

    assert backoff.attempts == expected_attempts
    assert supervisor._thread is not None
    assert supervisor._thread.is_alive()


def test_stopping_during_worker_failure_recovery_stays_closed(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
    routing_failure: RuntimeError,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.ERROR, logger=_STREAMS_LOGGER)
    cache = CacheCore()
    stream = ScriptedStream([_insert_event(f"{FAILING_MARKER}-1")])
    database = ScriptedDatabase("db", [stream])
    supervisor = make_supervisor(as_database(database), cache, backoff=_long_backoff())
    supervisor.start()
    _wait_until(lambda: supervisor.health_status() is StreamHealthStatus.RECONNECTING)

    supervisor.stop()
    supervisor.stop()

    assert supervisor.health_status() is StreamHealthStatus.CLOSED
    assert cache.is_database_available("db") is False
    assert stream.closed
    assert len(database.watch_calls) == 1
    assert supervisor._thread is not None
    assert not supervisor._thread.is_alive()
    assert worker_failures(caplog, _STREAMS_LOGGER) == [routing_failure]


def test_a_stop_racing_a_successful_reopen_does_not_report_healthy(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    stream1 = ScriptedStream([OperationFailure("blip", code=1)])
    database = ScriptedDatabase("db", [stream1, ScriptedStream([])])
    supervisor = make_supervisor(
        as_database(database), _mock_cache(), backoff=_FAST_BACKOFF
    )

    def before_watch(index: NonNegativeInt) -> None:
        if index == 1:
            supervisor._stop_event.set()

    database._before_watch = before_watch
    watch_calls_after_reopen = 2

    supervisor.start()
    _wait_until(lambda: len(database.watch_calls) == watch_calls_after_reopen)
    assert supervisor._thread is not None
    supervisor._thread.join(timeout=2)

    assert supervisor.healthy is False
    assert all(
        isinstance(stream, ScriptedStream) and stream.closed
        for stream in database._script
    )


def test_stop_racing_a_successful_reopen_leaves_cache_unavailable(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cache = CacheCore()
    supervisor = make_supervisor(as_database(ScriptedDatabase("db", [])), cache)
    healthy_update_started = threading.Event()
    release_healthy_update = threading.Event()
    closed_update_started = threading.Event()
    original_set_database_available = CacheCore.set_database_available

    def delayed_set_database_available(
        self: CacheCore, database: str, *, available: bool
    ) -> None:
        if available:
            healthy_update_started.set()
            release_healthy_update.wait(timeout=2)
        else:
            closed_update_started.set()
        original_set_database_available(self, database, available=available)

    monkeypatch.setattr(
        CacheCore, "set_database_available", delayed_set_database_available
    )
    healthy_thread = threading.Thread(
        target=supervisor._set_health, args=(StreamHealth.HEALTHY,)
    )
    closed_thread = threading.Thread(
        target=supervisor._set_health, args=(StreamHealth.CLOSED,)
    )

    healthy_thread.start()
    assert healthy_update_started.wait(timeout=2)
    closed_thread.start()
    closed_update_started.wait(timeout=0.1)
    release_healthy_update.set()
    healthy_thread.join(timeout=2)
    closed_thread.join(timeout=2)

    assert supervisor.healthy is False
    assert _attempt_admission(cache, "db") is AdmissionOutcome.DECLINED_UNAVAILABLE


def test_stop_prevents_recovery_from_restoring_cache_eligibility(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    cache = CacheCore()
    supervisor = make_supervisor(as_database(ScriptedDatabase("db", [])), cache)
    supervisor._stop_event.set()

    supervisor._set_health(StreamHealth.HEALTHY)

    assert supervisor.healthy is False
    assert _attempt_admission(cache, "db") is AdmissionOutcome.DECLINED_UNAVAILABLE


def test_stop_interrupts_an_in_progress_backoff_wait(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    entered_backoff = threading.Event()

    def before_watch(index: NonNegativeInt) -> None:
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

    supervisor.start()
    _wait_until(entered_backoff.is_set)
    supervisor.stop()

    assert supervisor.healthy is False


def test_stop_event_set_during_an_unresumable_clear_exits_the_retry_loop(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    stream1 = ScriptedStream([OperationFailure("blip", code=1)])
    database = ScriptedDatabase(
        "db", [stream1, OperationFailure("history lost", code=286)]
    )
    supervisor = make_supervisor(
        as_database(database), _mock_cache(), backoff=_FAST_BACKOFF
    )

    def before_watch(index: NonNegativeInt) -> None:
        if index == 1:
            supervisor._stop_event.set()

    database._before_watch = before_watch
    watch_calls_before_stop = 2

    supervisor.start()
    _wait_until(lambda: len(database.watch_calls) == watch_calls_before_stop)


@pytest.mark.parametrize(
    "failure",
    [
        pytest.param(OperationFailure("blip", code=1), id="resumable-error"),
        pytest.param(NetworkTimeout("no poll response"), id="poll-timeout"),
    ],
)
def test_handle_stream_failure_is_a_no_op_once_stop_was_already_requested(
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

    supervisor.start()

    assert len(database.watch_calls) == 1
    assert caplog.records == []


def test_start_raises_when_called_more_than_once(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    database = ScriptedDatabase("db", [ScriptedStream([])])
    supervisor = make_supervisor(as_database(database), _mock_cache())

    supervisor.start()
    with pytest.raises(StreamLifecycleError):
        supervisor.start()


@pytest.mark.parametrize(
    "close_error",
    [
        pytest.param(None, id="close-succeeds"),
        pytest.param(ConnectionFailure("cursor close failed"), id="close-fails"),
    ],
)
def test_unexpected_stream_closure_triggers_reconnect_instead_of_staying_healthy(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
    close_error: Exception | None,
) -> None:
    stream1 = ScriptedStream([CURSOR_CLOSED], close_error=close_error)
    database = ScriptedDatabase("db", [stream1, ScriptedStream([])])
    supervisor = make_supervisor(
        as_database(database), _mock_cache(), backoff=_FAST_BACKOFF
    )
    watch_calls_after_recovery = 2

    supervisor.start()
    _wait_until(lambda: len(database.watch_calls) == watch_calls_after_recovery)
    _wait_until(lambda: supervisor.healthy)


def test_stream_poll_is_counted_when_the_cursor_closes(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    cache = CacheCore(CacheConfig(enable_telemetry=True))
    stream1 = ScriptedStream([CURSOR_CLOSED])
    database = ScriptedDatabase("db", [stream1, ScriptedStream([])])
    supervisor = make_supervisor(as_database(database), cache, backoff=_FAST_BACKOFF)

    supervisor.start()
    _wait_until(lambda: cache.stream_cost_snapshot("db").stream_polls >= 1)


def test_stream_survives_events_with_non_default_codec_values(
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

    supervisor.start()
    _wait_until(lambda: cache.stream_cost_snapshot("db").logical_event_bytes > 0)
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
def test_invalidation_survives_unencodable_logical_bytes(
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

    supervisor.start()
    _wait_until(lambda: cache.stream_cost_snapshot("db").invalidations >= 1)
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


def test_clears_the_cache_when_reconnecting_without_a_resume_token(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    cache = _mock_cache()
    stream1 = ScriptedStream([OperationFailure("blip before any event", code=1)])
    database = ScriptedDatabase("db", [stream1, ScriptedStream([])])
    supervisor = make_supervisor(as_database(database), cache, backoff=_FAST_BACKOFF)
    watch_calls_after_reconnect = 2

    supervisor.start()
    _wait_until(lambda: len(database.watch_calls) == watch_calls_after_reconnect)
    calls_to_clear = 2
    assert cache.clear_database.call_args_list == [call("db")] * calls_to_clear
    assert "resume_after" not in database.watch_calls[1]
    assert "start_after" not in database.watch_calls[1]
    _wait_until(lambda: supervisor.healthy)


def test_clears_known_namespaces_when_resume_history_is_lost(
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

    supervisor.start()
    _wait_until(lambda: len(database.watch_calls) == watch_calls_after_recovery)
    calls_to_clear = 2
    assert cache.clear_database.call_args_list == [call("db")] * calls_to_clear
    assert "resume_after" not in database.watch_calls[2]
    assert "start_after" not in database.watch_calls[2]
    _wait_until(lambda: supervisor.healthy)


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
def test_reopens_with_start_after_following_a_database_invalidation_event(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
    invalidate_event: BsonDict,
) -> None:
    cache = _mock_cache()
    cache.namespaces_for_database.return_value = [NamespaceId("db", "coll")]
    stream1 = ScriptedStream([_insert_event("tok-1"), invalidate_event])
    database = ScriptedDatabase("db", [stream1, ScriptedStream([])])
    supervisor = make_supervisor(as_database(database), cache, backoff=_FAST_BACKOFF)
    watch_calls_after_reopen = 2

    supervisor.start()
    _wait_until(lambda: len(database.watch_calls) == watch_calls_after_reopen)
    assert database.watch_calls[1]["start_after"] == invalidate_event["_id"]
    assert "resume_after" not in database.watch_calls[1]
    cache.clear_database.assert_called_once_with("db")
    cache.drop_namespace.assert_called_once_with(NamespaceId("db", "coll"))
    _wait_until(lambda: supervisor.healthy)


def test_coordinator_starts_one_independent_stream_per_active_database(
    make_coordinator: Callable[..., ChangeStreamCoordinator],
) -> None:
    databases = {
        "first": ScriptedDatabase("first", [ScriptedStream([])]),
        "second": ScriptedDatabase("second", [ScriptedStream([])]),
    }
    client = Mock()
    client.__getitem__ = Mock(side_effect=databases.__getitem__)
    coordinator = make_coordinator(client, _mock_cache(enable_telemetry=True))

    first = coordinator.activate_database("first")
    second = coordinator.activate_database("second")
    same_first = coordinator.activate_database("first")

    assert first is not None
    assert second is not None
    assert first is not second
    assert first is same_first
    assert (
        coordinator.stream_health_snapshot("first").status is StreamHealthStatus.HEALTHY
    )
    assert _is_healthy(first) is True
    assert _is_healthy(second) is True

    coordinator.close()

    assert (
        coordinator.stream_health_snapshot("first").status is StreamHealthStatus.CLOSED
    )
    assert (
        coordinator.stream_health_snapshot("untouched").status
        is StreamHealthStatus.CLOSED
    )
    assert _is_healthy(first) is False
    assert _is_healthy(second) is False


@pytest.mark.parametrize("standalone", [False, True], ids=["old-server", "standalone"])
def test_activate_database_bypasses_when_startup_is_unsupported(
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

    assert coordinator.activate_database("db") is None

    assert "will bypass the cache" in caplog.text
    assert ("installation/#local-mongodb" in caplog.text) is standalone
    assert _attempt_admission(cache, "db") is AdmissionOutcome.DECLINED_UNAVAILABLE
    assert (
        coordinator.stream_health_snapshot("db").status
        is StreamHealthStatus.STARTUP_FAILED
    )
    assert coordinator._supervisors == {}


def test_cache_use_is_bypassed_until_start_completes(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    release = threading.Event()

    def before_watch(_index: NonNegativeInt) -> None:
        release.wait(timeout=2)

    database = ScriptedDatabase("db", [ScriptedStream([])], before_watch=before_watch)
    cache = CacheCore()
    supervisor = make_supervisor(as_database(database), cache)

    assert _attempt_admission(cache, "db") is AdmissionOutcome.DECLINED_UNAVAILABLE

    thread = threading.Thread(target=supervisor.start)
    thread.start()
    _wait_until(lambda: len(database.watch_calls) == 1)
    assert _attempt_admission(cache, "db") is AdmissionOutcome.DECLINED_UNAVAILABLE

    release.set()
    thread.join()

    assert _attempt_admission(cache, "db") is AdmissionOutcome.ADMITTED


def test_cache_use_is_bypassed_while_reconnecting_and_restored_once_healthy(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    release = threading.Event()
    watch_calls_before_release = 2

    def before_watch(index: NonNegativeInt) -> None:
        if index == 1:
            release.wait(timeout=2)

    stream1 = ScriptedStream([_insert_event(), OperationFailure("blip", code=1)])
    database = ScriptedDatabase(
        "db", [stream1, ScriptedStream([])], before_watch=before_watch
    )
    cache = CacheCore()
    supervisor = make_supervisor(as_database(database), cache, backoff=_FAST_BACKOFF)

    supervisor.start()
    _wait_until(lambda: len(database.watch_calls) == watch_calls_before_release)
    assert supervisor.healthy is False
    assert _attempt_admission(cache, "db") is AdmissionOutcome.DECLINED_UNAVAILABLE

    release.set()
    _wait_until(lambda: supervisor.healthy)

    assert _attempt_admission(cache, "db") is AdmissionOutcome.ADMITTED


def test_cache_use_is_bypassed_after_stop(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    cache = CacheCore()
    database = ScriptedDatabase("db", [ScriptedStream([])])
    supervisor = make_supervisor(as_database(database), cache)

    supervisor.start()
    assert _attempt_admission(cache, "db") is AdmissionOutcome.ADMITTED

    supervisor.stop()

    assert _attempt_admission(cache, "db") is AdmissionOutcome.DECLINED_UNAVAILABLE


def test_cache_use_is_bypassed_while_stop_waits_for_stream_cleanup(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    cache = CacheCore()
    stream = _BlockingCloseStream([])
    supervisor = make_supervisor(as_database(ScriptedDatabase("db", [stream])), cache)
    supervisor.start()
    stop_thread = threading.Thread(target=supervisor.stop)

    stop_thread.start()
    assert stream.close_started.wait(timeout=2)
    outcome = _attempt_admission(cache, "db")
    stream.release_close.set()
    stop_thread.join(timeout=2)

    assert not stop_thread.is_alive()
    assert outcome is AdmissionOutcome.DECLINED_UNAVAILABLE


def test_stop_joins_the_worker_when_stream_close_raises(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    stream = _CloseRaisesStream()
    supervisor = make_supervisor(
        as_database(ScriptedDatabase("db", [stream])), CacheCore()
    )
    supervisor.start()
    with ThreadPoolExecutor(max_workers=1) as executor:
        stop = executor.submit(supervisor.stop)
        assert stream.close_started.wait(timeout=2)
        completed_before_worker_exit = stop.done()
        stream.release_next.set()

        assert stop.result(timeout=2) is None

    assert not completed_before_worker_exit
    assert supervisor._thread is not None
    assert not supervisor._thread.is_alive()


def test_cache_use_stays_bypassed_when_startup_fails(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    cache = CacheCore()
    database = ScriptedDatabase("db", [ConnectionFailure("down")])
    supervisor = make_supervisor(as_database(database), cache)

    with pytest.raises(StreamStartupError):
        supervisor.start()

    assert _attempt_admission(cache, "db") is AdmissionOutcome.DECLINED_UNAVAILABLE


def test_a_fresh_start_clears_cache_state_left_over_from_before_it_existed(
    make_supervisor: Callable[..., DatabaseStreamSupervisor],
) -> None:
    cache = CacheCore()
    namespace = NamespaceId("db", "coll")
    capture = cache.begin_identity_admission(namespace, "doc-1")
    cache.admit_identity(capture, "full", {"v": "stale"})
    assert cache.lookup_identity(namespace, "doc-1", "full").hit

    database = ScriptedDatabase("db", [ScriptedStream([])])
    supervisor = make_supervisor(as_database(database), cache)

    supervisor.start()
    _wait_until(lambda: supervisor.healthy)

    assert cache.lookup_identity(namespace, "doc-1", "full").hit is False


def test_coordinator_health_replaces_startup_failure_on_retry(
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
    assert coordinator.activate_database("db") is None
    assert (
        coordinator.stream_health_snapshot("db").status
        is StreamHealthStatus.STARTUP_FAILED
    )
    assert coordinator.activate_database("db") is None
    assert len(database.watch_calls) == 1
    clock.return_value = coordinator._activations["db"].retry.deadline
    assert coordinator.activate_database("db") is not None
    assert coordinator._activations == {}
    assert coordinator.stream_health_snapshot("db").status is StreamHealthStatus.HEALTHY
    assert len(database.watch_calls) == 2


@pytest.fixture(params=[0, 1], ids=["startup", "reconnect"])
def paused_coordinator(
    request: pytest.FixtureRequest,
    make_coordinator: Callable[..., ChangeStreamCoordinator],
) -> Iterator[PausedCoordinator]:
    release = threading.Event()
    entered = threading.Event()

    def before_watch(index: NonNegativeInt) -> None:
        if index == request.param:
            entered.set()
            assert release.wait(5)

    streams = (
        (ScriptedStream([]),)
        if request.param == 0
        else (ScriptedStream([ConnectionFailure("reconnect")]), ScriptedStream([]))
    )
    database = ScriptedDatabase("db", list(streams), before_watch=before_watch)
    client = Mock()
    client.__getitem__ = Mock(return_value=as_database(database))
    coordinator = make_coordinator(
        client, CacheCore(CacheConfig(enable_telemetry=True))
    )
    with ThreadPoolExecutor(max_workers=1) as executor:
        activation = executor.submit(coordinator.activate_database, "db")
        assert entered.wait(5)
        try:
            yield PausedCoordinator(
                coordinator=coordinator,
                release=release,
                activation=activation,
                executor=executor,
                streams=streams,
                phase=request.param,
            )
        finally:
            release.set()
            activation.result(timeout=5)


def test_coordinator_health_inspection_during_io_does_not_deadlock(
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
    assert activation.result(timeout=5) is not None
    _wait_until(
        lambda: (
            coordinator.stream_health_snapshot("db").status
            is StreamHealthStatus.HEALTHY
        )
    )


@pytest.mark.parametrize("paused_coordinator", [1], indirect=True, ids=["reconnect"])
def test_stop_waits_for_an_in_flight_reopen_and_closes_its_stream(
    paused_coordinator: PausedCoordinator,
) -> None:
    supervisor = paused_coordinator["activation"].result(timeout=5)
    assert supervisor is not None
    initial, replacement = paused_coordinator["streams"]

    stopping = paused_coordinator["executor"].submit(supervisor.stop)
    _wait_until(lambda: initial.closed)
    assert not stopping.done()

    paused_coordinator["release"].set()
    assert stopping.result(timeout=5) is None
    assert replacement.closed
    assert supervisor._stream is None
    assert supervisor._thread is not None
    assert not supervisor._thread.is_alive()
    assert not supervisor.healthy
