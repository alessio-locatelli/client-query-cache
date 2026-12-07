from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol, Self

from client_query_cache._core import stream_events
from client_query_cache._types import NonNegativeFloat, NonNegativeInt, PositiveInt
from development.benchmarks.stream_cost.errors import BenchmarkConfigurationError

if TYPE_CHECKING:
    from collections.abc import Mapping
    from types import TracebackType

    from client_query_cache._core.contracts import LocalCacheCore


@dataclass(frozen=True, slots=True)
class LagCaptureWindowConfig:
    window_count: PositiveInt
    events_per_window: PositiveInt
    min_separation_events: NonNegativeInt

    def __post_init__(self) -> None:
        if self.window_count <= 0:
            message = "window_count must be positive"
            raise BenchmarkConfigurationError(message)
        if self.events_per_window <= 0:
            message = "events_per_window must be positive"
            raise BenchmarkConfigurationError(message)
        if self.min_separation_events < 0:
            message = "min_separation_events must not be negative"
            raise BenchmarkConfigurationError(message)


DEFAULT_LAG_CAPTURE_WINDOW_CONFIG = LagCaptureWindowConfig(
    window_count=10, events_per_window=100, min_separation_events=0
)


@dataclass(frozen=True, slots=True)
class InvalidationApplyReading:
    wall_seconds: NonNegativeFloat
    monotonic_seconds: NonNegativeFloat


@dataclass(frozen=True, slots=True)
class LagCaptureSnapshot:
    invalidations: NonNegativeInt
    lag_windows: tuple[tuple[float, ...], ...]
    apply_readings: tuple[InvalidationApplyReading, ...]


class LagCaptureWindows:
    __slots__ = ("_config", "_current", "_separation_remaining", "_windows")

    def __init__(self, config: LagCaptureWindowConfig) -> None:
        self._config = config
        self._windows: deque[tuple[float, ...]] = deque(maxlen=config.window_count)
        self._current: list[float] = []
        self._separation_remaining = 0

    def record(self, raw_lag_seconds: float) -> bool:
        if self._separation_remaining > 0:
            self._separation_remaining -= 1
            return False
        self._current.append(raw_lag_seconds)
        if len(self._current) < self._config.events_per_window:
            return True
        self._windows.append(tuple(self._current))
        self._current = []
        self._separation_remaining = self._config.min_separation_events
        return True

    def snapshot(self) -> tuple[tuple[float, ...], ...]:
        return tuple(self._windows)


class _DatabaseCapture:
    __slots__ = ("_apply_readings", "_invalidations", "_windows")

    def __init__(self, config: LagCaptureWindowConfig) -> None:
        self._invalidations = 0
        self._windows = LagCaptureWindows(config)
        self._apply_readings: deque[InvalidationApplyReading] = deque(
            maxlen=(config.window_count + 1) * config.events_per_window
        )

    def record(self, raw_lag_seconds: float, reading: InvalidationApplyReading) -> None:
        self._invalidations += 1
        if self._windows.record(raw_lag_seconds):
            self._apply_readings.append(reading)

    def snapshot(self) -> LagCaptureSnapshot:
        return LagCaptureSnapshot(
            self._invalidations, self._windows.snapshot(), tuple(self._apply_readings)
        )


EMPTY_LAG_CAPTURE_SNAPSHOT = LagCaptureSnapshot(0, (), ())


class _InvalidationRecorder(Protocol):
    def __call__(
        self, cache: LocalCacheCore, database: str, event: Mapping[str, Any]
    ) -> None: ...


class InvalidationLagCapture:
    __slots__ = ("_config", "_core", "_databases", "_lock", "_original")

    def __init__(
        self,
        core: LocalCacheCore,
        config: LagCaptureWindowConfig = DEFAULT_LAG_CAPTURE_WINDOW_CONFIG,
    ) -> None:
        self._core = core
        self._config = config
        self._lock = threading.Lock()
        self._databases: dict[str, _DatabaseCapture] = {}
        self._original: _InvalidationRecorder | None = None

    def __enter__(self) -> Self:
        original = stream_events._record_invalidation
        self._original = original

        def record_invalidation(
            cache: LocalCacheCore, database: str, event: Mapping[str, Any]
        ) -> None:
            if cache is self._core:
                self._record(database, event)
            original(cache, database, event)

        stream_events._record_invalidation = record_invalidation
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        assert self._original is not None
        stream_events._record_invalidation = self._original
        self._original = None

    def _record(self, database: str, event: Mapping[str, Any]) -> None:
        wall_seconds = time.time()
        monotonic_seconds = time.monotonic()
        raw_lag_seconds = wall_seconds - stream_events._wall_time_seconds(
            event["wallTime"]
        )
        reading = InvalidationApplyReading(wall_seconds, monotonic_seconds)
        with self._lock:
            try:
                capture = self._databases[database]
            except KeyError:
                capture = _DatabaseCapture(self._config)
                self._databases[database] = capture
            capture.record(raw_lag_seconds, reading)

    def snapshot(self, database: str) -> LagCaptureSnapshot:
        with self._lock:
            try:
                return self._databases[database].snapshot()
            except KeyError:
                return EMPTY_LAG_CAPTURE_SNAPSHOT
