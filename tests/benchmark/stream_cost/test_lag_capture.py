from __future__ import annotations

import dataclasses
import datetime as dt
from typing import Literal, get_type_hints

import pytest
from hypothesis import given
from hypothesis import strategies as st

from client_query_cache import CacheConfig
from client_query_cache._core import stream_events
from client_query_cache._core.keys import NamespaceId
from client_query_cache._core.stream_events import route_change_event
from client_query_cache._shared_index import LocalCacheCore as CacheCore
from client_query_cache._types import BsonDict, NonEmptyStr, NonNegativeInt
from development.benchmarks.stream_cost.errors import BenchmarkConfigurationError
from development.benchmarks.stream_cost.lag_capture import (
    EMPTY_LAG_CAPTURE_SNAPSHOT,
    InvalidationApplyReading,
    InvalidationLagCapture,
    LagCaptureWindowConfig,
    LagCaptureWindows,
)

pytestmark = pytest.mark.unit

_LAG_CONFIG_HINTS = get_type_hints(LagCaptureWindowConfig, include_extras=True)
_SINGLE_SAMPLE = LagCaptureWindowConfig(
    window_count=1, events_per_window=1, min_separation_events=0
)


def _cached_core(database: str = "db") -> CacheCore:
    core = CacheCore(CacheConfig(enable_telemetry=True))
    capture = core.begin_identity_admission(NamespaceId(database, "coll"), "doc-1")
    core.admit_identity(capture, "full", {"v": 1})
    return core


def _insert_event(wall_time: dt.datetime, database: str = "db") -> BsonDict:
    return {
        "operationType": "insert",
        "ns": {"db": database, "coll": "coll"},
        "documentKey": {"_id": "doc-1"},
        "wallTime": wall_time,
    }


@pytest.mark.parametrize(
    ("field", "invalid_value", "message"),
    [
        pytest.param(
            "window_count", 0, "window_count must be positive", id="zero_window_count"
        ),
        pytest.param(
            "window_count",
            -1,
            "window_count must be positive",
            id="negative_window_count",
        ),
        pytest.param(
            "events_per_window",
            0,
            "events_per_window must be positive",
            id="zero_events_per_window",
        ),
        pytest.param(
            "events_per_window",
            -1,
            "events_per_window must be positive",
            id="negative_events_per_window",
        ),
        pytest.param(
            "min_separation_events",
            -1,
            "min_separation_events must not be negative",
            id="negative_separation",
        ),
    ],
)
def test_lag_capture_window_config_rejects_invalid_values(
    field: Literal["window_count", "events_per_window", "min_separation_events"],
    invalid_value: int,
    message: NonEmptyStr,
) -> None:
    kwargs = {"window_count": 1, "events_per_window": 1, "min_separation_events": 0}
    kwargs[field] = invalid_value
    with pytest.raises(BenchmarkConfigurationError, match=message):
        LagCaptureWindowConfig(**kwargs)


@given(
    st.fixed_dictionaries(
        {name: st.from_type(hint) for name, hint in _LAG_CONFIG_HINTS.items()}
    )
)
def test_lag_capture_window_config_accepts_every_annotated_value(
    kwargs: dict[str, NonNegativeInt],
) -> None:
    assert dataclasses.asdict(LagCaptureWindowConfig(**kwargs)) == kwargs


@pytest.mark.parametrize(
    ("config", "recorded", "expected"),
    [
        pytest.param(
            LagCaptureWindowConfig(
                window_count=2, events_per_window=3, min_separation_events=0
            ),
            tuple(range(9)),
            ((3.0, 4.0, 5.0), (6.0, 7.0, 8.0)),
            id="fixed_contiguous_gap_free_blocks",
        ),
        pytest.param(
            LagCaptureWindowConfig(
                window_count=1, events_per_window=2, min_separation_events=0
            ),
            (0.0, 1.0, 2.0),
            ((0.0, 1.0),),
            id="completed_window_kept_until_a_replacement_fills",
        ),
        pytest.param(
            LagCaptureWindowConfig(
                window_count=2, events_per_window=2, min_separation_events=2
            ),
            tuple(range(8)),
            ((0.0, 1.0), (4.0, 5.0)),
            id="minimum_separation_between_windows",
        ),
        pytest.param(
            LagCaptureWindowConfig(
                window_count=1, events_per_window=2, min_separation_events=0
            ),
            (-0.25, -1.5),
            ((-0.25, -1.5),),
            id="signed_values_without_clamping",
        ),
    ],
)
def test_lag_capture_windows_snapshot(
    config: LagCaptureWindowConfig,
    recorded: tuple[float, ...],
    expected: tuple[tuple[float, ...], ...],
) -> None:
    windows = LagCaptureWindows(config)

    for value in recorded:
        windows.record(value)

    assert windows.snapshot() == expected


def test_lag_capture_windows_stays_within_its_configured_memory_bound() -> None:
    config = LagCaptureWindowConfig(
        window_count=3, events_per_window=10, min_separation_events=0
    )
    windows = LagCaptureWindows(config)

    for value in range(10_000):
        windows.record(value)
        assert len(windows._windows) <= config.window_count
        assert len(windows._current) < config.events_per_window

    captured = windows.snapshot()
    assert len(captured) == config.window_count
    assert all(len(window) == config.events_per_window for window in captured)


def test_lag_capture_windows_record_reports_whether_the_event_was_accepted() -> None:
    windows = LagCaptureWindows(
        LagCaptureWindowConfig(
            window_count=1, events_per_window=1, min_separation_events=1
        )
    )

    assert windows.record(1.0) is True
    assert windows.record(2.0) is False
    assert windows.record(3.0) is True


def test_capture_records_signed_lag_and_apply_reading_for_its_core() -> None:
    core = _cached_core()
    future_wall_time = dt.datetime.now(dt.UTC) + dt.timedelta(hours=1)

    with InvalidationLagCapture(core, _SINGLE_SAMPLE) as capture:
        route_change_event(core, "db", _insert_event(future_wall_time))

    snapshot = capture.snapshot("db")
    assert snapshot.invalidations == 1
    ((sample,),) = snapshot.lag_windows
    assert sample < 0
    (reading,) = snapshot.apply_readings
    assert isinstance(reading, InvalidationApplyReading)
    assert core.stream_cost_snapshot("db").invalidations == 1


def test_capture_excludes_separator_events_from_apply_readings() -> None:
    core = _cached_core()
    config = LagCaptureWindowConfig(
        window_count=2, events_per_window=1, min_separation_events=1
    )

    with InvalidationLagCapture(core, config) as capture:
        for _ in range(3):
            route_change_event(core, "db", _insert_event(dt.datetime.now(dt.UTC)))
            capture_token = core.begin_identity_admission(
                NamespaceId("db", "coll"), "doc-1"
            )
            core.admit_identity(capture_token, "full", {"v": 1})

    snapshot = capture.snapshot("db")
    assert snapshot.invalidations == 3
    assert len(snapshot.lag_windows) == 2
    assert len(snapshot.apply_readings) == 2


def test_capture_ignores_other_cores_and_untouched_databases() -> None:
    measured = _cached_core()
    other = _cached_core()

    with InvalidationLagCapture(measured) as capture:
        route_change_event(other, "db", _insert_event(dt.datetime.now(dt.UTC)))

    assert capture.snapshot("db") == EMPTY_LAG_CAPTURE_SNAPSHOT
    assert other.stream_cost_snapshot("db").invalidations == 1


def test_nested_captures_each_see_their_own_core_and_restore_the_recorder() -> None:
    original = stream_events._record_invalidation
    first = _cached_core()
    second = _cached_core()

    with (
        InvalidationLagCapture(first, _SINGLE_SAMPLE) as first_capture,
        InvalidationLagCapture(second, _SINGLE_SAMPLE) as second_capture,
    ):
        route_change_event(first, "db", _insert_event(dt.datetime.now(dt.UTC)))
        route_change_event(second, "db", _insert_event(dt.datetime.now(dt.UTC)))

    assert stream_events._record_invalidation is original
    assert first_capture.snapshot("db").invalidations == 1
    assert second_capture.snapshot("db").invalidations == 1
