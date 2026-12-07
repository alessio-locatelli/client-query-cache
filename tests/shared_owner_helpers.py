from __future__ import annotations

from typing import TYPE_CHECKING

from client_query_cache._shared_index import OwnerIndex, SharedOwnerCore

if TYPE_CHECKING:
    from client_query_cache import CacheConfig
    from client_query_cache._types import PositiveFloat, PositiveInt

_PROGRESS_EXPIRY_NS = 60 * 10**9


def shared_owner_core(
    config: CacheConfig,
    databases: list[str],
    namespaces: PositiveInt,
    probe_ttl_seconds: PositiveFloat = 30.0,
    *,
    arena_bytes: PositiveInt = 64 * 1024,
) -> SharedOwnerCore:
    index = OwnerIndex(
        64, arena_bytes, len(databases), namespaces, 1, _PROGRESS_EXPIRY_NS
    )
    return SharedOwnerCore(config, index, databases, namespaces, probe_ttl_seconds)
