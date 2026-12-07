from __future__ import annotations

import threading
from collections import deque
from dataclasses import dataclass

from client_query_cache._types import NonNegativeInt

LAG_SAMPLE_CAPACITY = 1000


@dataclass(frozen=True, slots=True)
class StreamCostSnapshot:
    database: str
    stream_polls: NonNegativeInt
    logical_event_bytes: NonNegativeInt
    invalidations: NonNegativeInt


class StreamCostStatistics:
    __slots__ = (
        "_invalidations",
        "_lag_samples",
        "_lock",
        "_logical_event_bytes",
        "_stream_polls",
    )

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stream_polls = 0
        self._logical_event_bytes = 0
        self._invalidations = 0
        self._lag_samples: deque[float] = deque(maxlen=LAG_SAMPLE_CAPACITY)

    def record_poll(self) -> None:
        with self._lock:
            self._stream_polls += 1

    def record_logical_event_bytes(self, count: NonNegativeInt) -> None:
        with self._lock:
            self._logical_event_bytes += count

    def record_invalidation(self, raw_lag_seconds: float) -> None:
        with self._lock:
            self._invalidations += 1
            self._lag_samples.append(raw_lag_seconds)

    def discard_lag_samples(self) -> None:
        with self._lock:
            self._lag_samples.clear()

    def counters(self) -> tuple[NonNegativeInt, NonNegativeInt, NonNegativeInt]:
        with self._lock:
            return self._stream_polls, self._logical_event_bytes, self._invalidations

    def lag_samples(self) -> tuple[float, ...]:
        with self._lock:
            return tuple(self._lag_samples)


class StreamCostRegistry:
    __slots__ = ("_lock", "_streams")

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._streams: dict[str, StreamCostStatistics] = {}

    def _get_or_create(self, database: str) -> StreamCostStatistics:
        with self._lock:
            try:
                return self._streams[database]
            except KeyError:
                stats = StreamCostStatistics()
                self._streams[database] = stats
                return stats

    def _get(self, database: str) -> StreamCostStatistics | None:
        with self._lock:
            try:
                return self._streams[database]
            except KeyError:
                return None

    def record_poll(self, database: str) -> None:
        self._get_or_create(database).record_poll()

    def record_logical_event_bytes(self, database: str, count: NonNegativeInt) -> None:
        self._get_or_create(database).record_logical_event_bytes(count)

    def record_invalidation(self, database: str, raw_lag_seconds: float) -> None:
        self._get_or_create(database).record_invalidation(raw_lag_seconds)

    def discard_lag_samples(self, database: str) -> None:
        stats = self._get(database)
        if stats is not None:
            stats.discard_lag_samples()

    def snapshot(self, database: str) -> StreamCostSnapshot:
        stats = self._get(database)
        if stats is None:
            return StreamCostSnapshot(database, 0, 0, 0)
        return StreamCostSnapshot(database, *stats.counters())

    def lag_samples(self, database: str) -> tuple[float, ...]:
        stats = self._get(database)
        if stats is None:
            return ()
        return stats.lag_samples()

    def active_databases(self) -> list[str]:
        with self._lock:
            return list(self._streams)
