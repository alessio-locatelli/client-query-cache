from __future__ import annotations

import dataclasses
import datetime as dt
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Literal

import pytest
from bson.datetime_ms import DatetimeMS

from client_query_cache import CacheConfig
from client_query_cache._core.keys import NamespaceId
from client_query_cache._core.stream_cost import LAG_SAMPLE_CAPACITY
from client_query_cache._core.stream_events import route_change_event
from client_query_cache._shared_index import LocalCacheCore as CacheCore
from client_query_cache._types import BsonDict

if TYPE_CHECKING:
    from collections.abc import Callable

pytestmark = pytest.mark.unit

_WALL_TIME = dt.datetime(2024, 1, 1, tzinfo=dt.UTC)


@pytest.fixture
def core() -> CacheCore:
    return CacheCore(CacheConfig(enable_telemetry=True))


def _insert_event(wall_time: object, document_id: str = "doc-1") -> BsonDict:
    return {
        "operationType": "insert",
        "ns": {"db": "db", "coll": "coll"},
        "documentKey": {"_id": document_id},
        "wallTime": wall_time,
    }


def test_stream_cost_snapshot_is_immutable(core: CacheCore) -> None:
    snapshot = core.stream_cost_snapshot("db")
    with pytest.raises(dataclasses.FrozenInstanceError):
        snapshot.stream_polls = 99  # type: ignore[misc]


def test_stream_cost_snapshot_only_exposes_safe_primitive_fields(
    core: CacheCore,
) -> None:
    core.record_stream_poll("db")
    core.record_logical_event_bytes("db", 128)
    core.record_invalidation_applied("db", -0.01)
    snapshot = core.stream_cost_snapshot("db")

    for field in dataclasses.fields(snapshot):
        assert isinstance(getattr(snapshot, field.name), (str, int))
    assert all(
        isinstance(sample, float) for sample in core.invalidation_lag_samples("db")
    )


def test_stream_cost_snapshot_tracks_polls_bytes_and_invalidations(
    core: CacheCore,
) -> None:
    core.record_stream_poll("db")
    core.record_stream_poll("db")
    core.record_logical_event_bytes("db", 10)
    core.record_logical_event_bytes("db", 20)
    core.record_invalidation_applied("db", 0.5)

    snapshot = core.stream_cost_snapshot("db")

    assert snapshot.stream_polls == 2
    assert snapshot.logical_event_bytes == 30
    assert snapshot.invalidations == 1
    assert core.invalidation_lag_samples("db") == (0.5,)


def test_lag_samples_keep_the_most_recent_capacity_in_order(core: CacheCore) -> None:
    recorded = LAG_SAMPLE_CAPACITY + 5
    for value in range(recorded):
        core.record_invalidation_applied("db", value)

    assert core.invalidation_lag_samples("db") == tuple(range(5, recorded))
    assert core.stream_cost_snapshot("db").invalidations == recorded


def test_lag_samples_keep_signed_values_without_clamping(core: CacheCore) -> None:
    core.record_invalidation_applied("db", -0.25)
    core.record_invalidation_applied("db", -1.5)

    assert core.invalidation_lag_samples("db") == (-0.25, -1.5)


def test_stream_cost_is_scoped_per_database_stream(core: CacheCore) -> None:
    core.record_stream_poll("db_one")
    core.record_invalidation_applied("db_two", 1.0)

    assert core.stream_cost_snapshot("db_one").stream_polls == 1
    assert core.stream_cost_snapshot("db_one").invalidations == 0
    assert core.invalidation_lag_samples("db_one") == ()
    assert core.stream_cost_snapshot("db_two").stream_polls == 0
    assert core.stream_cost_snapshot("db_two").invalidations == 1
    assert core.invalidation_lag_samples("db_two") == (1.0,)
    assert set(core.active_stream_cost_databases()) == {"db_one", "db_two"}


@pytest.mark.parametrize(
    "operation",
    ["stream_cost_snapshot", "discard_lag_samples", "invalidation_lag_samples"],
)
def test_stream_cost_operation_does_not_register_an_untouched_database(
    core: CacheCore,
    operation: Literal[
        "stream_cost_snapshot", "discard_lag_samples", "invalidation_lag_samples"
    ],
) -> None:
    getattr(core, operation)("db")

    assert core.active_stream_cost_databases() == []
    assert core.stream_cost_snapshot("db").stream_polls == 0


def test_discard_lag_samples_keeps_counters_and_other_databases(
    core: CacheCore,
) -> None:
    for database in ("db_one", "db_two"):
        core.record_stream_poll(database)
        core.record_invalidation_applied(database, 1.0)

    core.discard_lag_samples("db_one")

    assert core.invalidation_lag_samples("db_one") == ()
    assert core.stream_cost_snapshot("db_one").stream_polls == 1
    assert core.stream_cost_snapshot("db_one").invalidations == 1
    assert core.invalidation_lag_samples("db_two") == (1.0,)


def test_discard_lag_samples_never_interleaves_with_an_in_flight_record(
    core: CacheCore,
) -> None:
    barrier = threading.Barrier(2)

    def _record() -> None:
        barrier.wait()
        core.record_invalidation_applied("db", 1.0)

    def _discard() -> None:
        barrier.wait()
        core.discard_lag_samples("db")

    for attempt in range(1, 201):
        core.discard_lag_samples("db")
        with ThreadPoolExecutor(max_workers=2) as pool:
            record_future = pool.submit(_record)
            discard_future = pool.submit(_discard)
            record_future.result()
            discard_future.result()

        assert core.stream_cost_snapshot("db").invalidations == attempt
        assert core.invalidation_lag_samples("db") in {(), (1.0,)}


def test_oversized_admission_increments_only_the_oversized_bypass_counter() -> None:
    core = CacheCore(
        CacheConfig(budget_bytes=1024, max_entry_bytes=32, enable_telemetry=True)
    )
    namespace = NamespaceId("db", "coll")
    capture = core.begin_identity_admission(namespace, "doc-1")

    core.admit_identity(capture, "full", {"v": "x" * 200})

    snapshot = core.snapshot()
    assert snapshot.oversized_bypasses == 1
    assert snapshot.bypasses == 0


def test_unavailable_database_bypass_does_not_touch_oversized_counter(
    namespace: NamespaceId,
) -> None:
    core = CacheCore(CacheConfig(enable_telemetry=True))
    core.set_database_available(namespace.database, available=False)

    core.lookup_identity(namespace, "doc-1", "full")

    snapshot = core.snapshot()
    assert snapshot.bypasses == 1
    assert snapshot.oversized_bypasses == 0


def test_uncached_namespace_write_event_records_no_invalidation_or_lag() -> None:
    core = CacheCore(CacheConfig(enable_telemetry=True))

    route_change_event(core, "db", _insert_event(_WALL_TIME))

    assert core.stream_cost_snapshot("db").invalidations == 0
    assert core.invalidation_lag_samples("db") == ()


@pytest.mark.parametrize(
    "to_wall_time",
    [
        pytest.param(lambda moment: moment, id="datetime"),
        pytest.param(DatetimeMS, id="datetime_ms"),
    ],
)
def test_cached_namespace_write_event_records_signed_invalidation_lag(
    core: CacheCore,
    to_wall_time: Callable[[dt.datetime], object],
) -> None:
    capture = core.begin_identity_admission(NamespaceId("db", "coll"), "doc-1")
    core.admit_identity(capture, "full", {"v": 1})
    future_wall_time = dt.datetime.now(dt.UTC) + dt.timedelta(hours=1)

    route_change_event(core, "db", _insert_event(to_wall_time(future_wall_time)))

    assert core.stream_cost_snapshot("db").invalidations == 1
    (sample,) = core.invalidation_lag_samples("db")
    assert sample < 0


@pytest.mark.parametrize(
    ("collections", "event"),
    [
        pytest.param(
            ("first", "second"),
            {"operationType": "invalidate", "wallTime": _WALL_TIME},
            id="invalidate_clearing_several_namespaces",
        ),
        pytest.param(
            ("old_coll", "new_coll"),
            {
                "operationType": "rename",
                "ns": {"db": "db", "coll": "old_coll"},
                "to": {"db": "db", "coll": "new_coll"},
                "wallTime": _WALL_TIME,
            },
            id="rename_touching_both_namespaces",
        ),
    ],
)
def test_multi_namespace_event_records_one_lag_sample(
    collections: tuple[str, ...], event: BsonDict
) -> None:
    core = CacheCore(CacheConfig(enable_telemetry=True))
    for collection in collections:
        capture = core.capture_namespace_generation(NamespaceId("db", collection))
        core.admit_namespace(capture, "query", [1])

    route_change_event(core, "db", event)

    assert core.stream_cost_snapshot("db").invalidations == 1
    assert len(core.invalidation_lag_samples("db")) == 1


def test_stream_cost_snapshot_never_carries_document_or_resume_token_content() -> None:
    core = CacheCore(CacheConfig(enable_telemetry=True))
    namespace = NamespaceId("db", "coll")
    capture = core.begin_identity_admission(namespace, "doc-1")
    core.admit_identity(
        capture,
        "full",
        {"secret_field": "sensitive-account-secret"},  # pragma: allowlist secret
    )

    route_change_event(core, "db", _insert_event(_WALL_TIME, "resume-token-abc123"))

    snapshot = core.stream_cost_snapshot("db")
    rendered = str(dataclasses.astuple(snapshot))
    assert "sensitive-account-secret" not in rendered
    assert "resume-token-abc123" not in rendered
