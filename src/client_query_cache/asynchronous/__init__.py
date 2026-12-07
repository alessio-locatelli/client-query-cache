from typing import TYPE_CHECKING

from client_query_cache._core.config import CacheConfig
from client_query_cache._core.selective_invalidation import SelectiveInvalidation
from client_query_cache._core.snapshots import (
    BypassReason,
    BypassReasonCount,
    CacheSnapshot,
)
from client_query_cache._core.stream_cost import StreamCostSnapshot
from client_query_cache._core.stream_health import (
    StreamHealthSnapshot,
    StreamHealthStatus,
)
from client_query_cache._shared.diagnostics import (
    SharedBypassReason,
    SharedBypassReasonCount,
    SharedCacheStatistics,
    SharedCapacityUsage,
    SharedDatabaseHealth,
    SharedOwnerSnapshot,
    SharedStreamStatus,
)

from ._collection import CachedCollection
from ._database import CachedDatabase
from ._manager import CacheManager

__all__ = [
    "BypassReason",
    "BypassReasonCount",
    "CacheConfig",
    "CacheManager",
    "CacheSnapshot",
    "CachedCollection",
    "CachedDatabase",
    "SelectiveInvalidation",
    "SharedBypassReason",
    "SharedBypassReasonCount",
    "SharedCacheManager",
    "SharedCacheStatistics",
    "SharedCachedCollection",
    "SharedCachedDatabase",
    "SharedCapacityUsage",
    "SharedDatabaseHealth",
    "SharedOwnerSnapshot",
    "SharedStreamStatus",
    "StreamCostSnapshot",
    "StreamHealthSnapshot",
    "StreamHealthStatus",
]

if TYPE_CHECKING:
    from ._shared import (
        SharedCachedCollection,
        SharedCachedDatabase,
        SharedCacheManager,
    )


def __getattr__(name: str) -> object:
    if name in {"SharedCacheManager", "SharedCachedCollection", "SharedCachedDatabase"}:
        from . import _shared  # noqa: PLC0415 - Resolve shared exports after both adapter packages initialize.

        return getattr(_shared, name)
    raise AttributeError(name)
