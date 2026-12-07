from __future__ import annotations

from typing import TYPE_CHECKING

from client_query_cache import CacheClosedError
from client_query_cache._core.keys import NamespaceId

if TYPE_CHECKING:
    from client_query_cache._core.contracts import LocalCacheCore

_PROBE_NAMESPACE = NamespaceId("lifecycle", "probe")


def is_closed(core: LocalCacheCore) -> bool:
    try:
        core.lookup_identity(_PROBE_NAMESPACE, 0, None)
    except CacheClosedError:
        return True
    return False
