from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from client_query_cache._types import NonNegativeInt, PositiveInt


class BypassReason(StrEnum):
    SESSION = "session"
    READ_PROFILE = "read_profile"
    UNSUPPORTED_OPTIONS = "unsupported_options"
    UNSAFE_FILTER = "unsafe_filter"
    UNSAFE_PROJECTION = "unsafe_projection"
    UNSAFE_PIPELINE = "unsafe_pipeline"
    UNCANONICALIZABLE_KEY = "uncanonicalizable_key"
    MISSING_COLLECTION = "missing_collection"
    VIEW_COLLECTION = "view_collection"
    TIME_SERIES_COLLECTION = "time_series_collection"
    SYSTEM_COLLECTION = "system_collection"
    METADATA_UNAVAILABLE = "metadata_unavailable"
    NAMESPACE_CAPACITY = "namespace_capacity"
    STREAM_UNAVAILABLE = "stream_unavailable"
    ADMISSION_INVALIDATED = "admission_invalidated"


@dataclass(frozen=True, slots=True)
class BypassReasonCount:
    reason: BypassReason
    count: NonNegativeInt


_EMPTY_BYPASS_REASONS = tuple(BypassReasonCount(reason, 0) for reason in BypassReason)


@dataclass(frozen=True, slots=True)
class CacheSnapshot:
    used_bytes: NonNegativeInt
    budget_bytes: PositiveInt
    entry_count: NonNegativeInt
    hits: NonNegativeInt
    misses: NonNegativeInt
    evictions: NonNegativeInt
    bypasses: NonNegativeInt
    oversized_bypasses: NonNegativeInt
    bypass_reasons: tuple[BypassReasonCount, ...] = _EMPTY_BYPASS_REASONS
    max_entries: PositiveInt | None = None
    key_size_declines: NonNegativeInt = 0
    entry_capacity_declines: NonNegativeInt = 0
