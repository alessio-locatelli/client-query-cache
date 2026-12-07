from __future__ import annotations

import sys
from typing import TYPE_CHECKING

from bson.errors import BSONError

from client_query_cache._core.canonical import _CanonicalTag
from client_query_cache._core.codec import decode_value, encode_value
from client_query_cache._core.config import CacheConfig
from client_query_cache._core.entries import (
    _DEFERRED_MISS,
    _MISS,
    AdmissionOutcome,
    LookupResult,
)
from client_query_cache._core.errors import (
    CacheClosedError,
    UnsupportedCacheRequestError,
    telemetry_disabled,
)
from client_query_cache._core.find_reads import PreparedFindRead, find_discriminator
from client_query_cache._core.keys import canonical_alias_key
from client_query_cache._core.order_sensitive_keys import _ORDERED
from client_query_cache._core.snapshots import (
    BypassReason,
    BypassReasonCount,
    CacheSnapshot,
)
from client_query_cache._core.stream_cost import StreamCostRegistry
from client_query_cache._types import NonEmpty, NonNegativeInt, PositiveInt

if TYPE_CHECKING:
    from typing import Any

    from bson.codec_options import CodecOptions

_REASONS = tuple(BypassReason)

type NativeStatistics = tuple[
    NonNegativeInt,
    NonNegativeInt,
    NonNegativeInt,
    NonNegativeInt,
    NonNegativeInt,
    NonNegativeInt,
    NonEmpty[list[NonNegativeInt]],
    NonNegativeInt,
    NonNegativeInt,
]


type NativeSetup = tuple[
    CacheConfig,
    PositiveInt,
    PositiveInt,
    PositiveInt,
    StreamCostRegistry | None,
    PositiveInt | None,
    PositiveInt | None,
]


def initialize(config: CacheConfig | None) -> NativeSetup:
    resolved = CacheConfig() if config is None else config
    # No Python bytes object or resident set can exceed the address space.
    # Keep the caller's unbounded integer configuration for inspection.
    return (
        resolved,
        min(resolved.budget_bytes, sys.maxsize),
        min(resolved.max_entry_bytes, sys.maxsize),
        min(resolved.max_namespaces, sys.maxsize),
        StreamCostRegistry() if resolved.enable_telemetry else None,
        None
        if resolved.max_entries is None
        else min(resolved.max_entries, sys.maxsize),
        None
        if resolved.max_key_bytes is None
        else min(resolved.max_key_bytes, sys.maxsize),
    )


def decoded_value(
    encoded: bytes, codec_options: CodecOptions[Any] | None
) -> LookupResult:
    return LookupResult(hit=True, value=decode_value(encoded, codec_options))


def decoded_find(
    encoded: bytes,
    limit: int,
    codec_options: CodecOptions[Any] | None,
) -> LookupResult:
    documents: list[object] = decode_value(encoded, codec_options)  # type: ignore[assignment]
    if not isinstance(limit, bool) and limit > 0:
        documents = documents[:limit]
    return LookupResult(hit=True, value=documents)


def snapshot(statistics: NativeStatistics, config: CacheConfig) -> CacheSnapshot:
    (
        used,
        count,
        hits,
        misses,
        evictions,
        oversized,
        reasons,
        key_size_declines,
        entry_capacity_declines,
    ) = statistics
    return CacheSnapshot(
        used_bytes=used,
        budget_bytes=config.budget_bytes,
        entry_count=count,
        hits=hits,
        misses=misses,
        evictions=evictions,
        bypasses=sum(reasons),
        oversized_bypasses=oversized,
        bypass_reasons=tuple(map(BypassReasonCount, _REASONS, reasons, strict=True)),
        max_entries=config.max_entries,
        key_size_declines=key_size_declines,
        entry_capacity_declines=entry_capacity_declines,
    )


_OPERATIONS = (
    initialize,
    _ORDERED,
    encode_value,
    decoded_value,
    decoded_find,
    snapshot,
    canonical_alias_key,
    find_discriminator,
    PreparedFindRead,
    CacheClosedError,
    UnsupportedCacheRequestError,
    BSONError,
    _MISS,
    _DEFERRED_MISS,
    tuple(AdmissionOutcome),
    _REASONS,
    sys.getsizeof,
    _CanonicalTag,
    telemetry_disabled,
)
