from typing import TYPE_CHECKING

from ._core.errors import (
    CacheClosedError,
    CacheConfigurationError,
    CacheError,
)
from ._server import (
    SharedBypassReason,
    SharedBypassReasonCount,
    SharedCacheConfig,
    SharedCacheConnection,
    SharedCacheServer,
    SharedCacheStatistics,
    SharedCapacityUsage,
    SharedDatabaseHealth,
    SharedOwnerSnapshot,
    SharedStreamStatus,
)
from .synchronous import (
    BypassReason,
    BypassReasonCount,
    CacheConfig,
    CachedCollection,
    CachedDatabase,
    CacheManager,
    CacheSnapshot,
    SelectiveInvalidation,
    StreamCostSnapshot,
    StreamHealthSnapshot,
    StreamHealthStatus,
)

if TYPE_CHECKING:
    from .synchronous import (
        SharedCachedCollection,
        SharedCachedDatabase,
        SharedCacheManager,
    )

__all__ = [
    "BypassReason",
    "BypassReasonCount",
    "CacheClosedError",
    "CacheConfig",
    "CacheConfigurationError",
    "CacheError",
    "CacheManager",
    "CacheSnapshot",
    "CachedCollection",
    "CachedDatabase",
    "SelectiveInvalidation",
    "SharedBypassReason",
    "SharedBypassReasonCount",
    "SharedCacheConfig",
    "SharedCacheConnection",
    "SharedCacheManager",
    "SharedCacheServer",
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


def __getattr__(name: str) -> object:
    if name in {
        "SharedCacheManager",
        "SharedCachedCollection",
        "SharedCachedDatabase",
    }:
        from . import synchronous  # noqa: PLC0415 - The owner does not use worker adapters.

        globals().update(
            SharedCacheManager=synchronous.SharedCacheManager,
            SharedCachedCollection=synchronous.SharedCachedCollection,
            SharedCachedDatabase=synchronous.SharedCachedDatabase,
        )
        return globals()[name]
    raise AttributeError(name)


def __dir__() -> list[str]:
    # Python calls this hook for dir(client_query_cache).
    return sorted(globals().keys() | __all__)
