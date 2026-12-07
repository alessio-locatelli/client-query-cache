import pkgutil
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

import client_query_cache
import client_query_cache.asynchronous
import client_query_cache.otel
import client_query_cache.synchronous
from client_query_cache import (
    CachedCollection,
    CachedDatabase,
    CacheManager,
    SharedCachedCollection,
    SharedCachedDatabase,
    SharedCacheManager,
)
from client_query_cache.asynchronous import (
    CachedCollection as AsyncCachedCollection,
)
from client_query_cache.asynchronous import (
    CachedDatabase as AsyncCachedDatabase,
)
from client_query_cache.asynchronous import (
    CacheManager as AsyncCacheManager,
)
from client_query_cache.asynchronous import (
    SharedCachedCollection as AsyncSharedCachedCollection,
)
from client_query_cache.asynchronous import (
    SharedCachedDatabase as AsyncSharedCachedDatabase,
)
from client_query_cache.asynchronous import (
    SharedCacheManager as AsyncSharedCacheManager,
)

if TYPE_CHECKING:
    from types import ModuleType

pytestmark = pytest.mark.unit

MANAGER_MEMBERS = {
    "client",
    "enable_telemetry",
    "get_cached_collection",
    "snapshot",
    "stream_health_snapshot",
    "stream_cost_snapshot",
    "active_stream_cost_databases",
    "close",
}
SHARED_MANAGER_MEMBERS = {
    "client",
    "close",
    "enable_telemetry",
    "get_cached_collection",
    "owner_snapshot",
    "snapshot",
}
DATABASE_MEMBERS = {"manager", "name", "raw"}
COLLECTION_MEMBERS = {
    "database",
    "name",
    "raw",
    "find_one",
    "find",
    "aggregate",
    "count_documents",
    "estimated_document_count",
    "distinct",
}


def public_members(cls: type) -> set[str]:
    return {name for name in dir(cls) if not name.startswith("_")}


@pytest.mark.parametrize(
    ("cls", "expected"),
    [
        pytest.param(CacheManager, MANAGER_MEMBERS, id="sync-manager"),
        pytest.param(AsyncCacheManager, MANAGER_MEMBERS, id="async-manager"),
        pytest.param(
            SharedCacheManager, SHARED_MANAGER_MEMBERS, id="sync-shared-manager"
        ),
        pytest.param(
            AsyncSharedCacheManager,
            SHARED_MANAGER_MEMBERS | {"attach"},
            id="async-shared-manager",
        ),
        pytest.param(CachedDatabase, DATABASE_MEMBERS, id="sync-database"),
        pytest.param(AsyncCachedDatabase, DATABASE_MEMBERS, id="async-database"),
        pytest.param(CachedCollection, COLLECTION_MEMBERS, id="sync-collection"),
        pytest.param(AsyncCachedCollection, COLLECTION_MEMBERS, id="async-collection"),
        pytest.param(SharedCachedDatabase, DATABASE_MEMBERS, id="sync-shared-database"),
        pytest.param(
            AsyncSharedCachedDatabase, DATABASE_MEMBERS, id="async-shared-database"
        ),
        pytest.param(
            SharedCachedCollection, COLLECTION_MEMBERS, id="sync-shared-collection"
        ),
        pytest.param(
            AsyncSharedCachedCollection,
            COLLECTION_MEMBERS,
            id="async-shared-collection",
        ),
    ],
)
def test_public_members_match_the_documented_surface(
    cls: type, expected: set[str]
) -> None:
    assert public_members(cls) == expected


@pytest.mark.parametrize(
    "manager_cls",
    [
        pytest.param(CacheManager, id="sync"),
        pytest.param(AsyncCacheManager, id="async"),
    ],
)
def test_manager_no_longer_offers_the_former_cached_accessor(
    manager_cls: type,
) -> None:
    assert not hasattr(manager_cls, "cached")


@pytest.mark.parametrize(
    "name",
    [
        "SharedBypassReason",
        "SharedBypassReasonCount",
        "SharedCacheStatistics",
        "SharedCapacityUsage",
        "SharedDatabaseHealth",
        "SharedOwnerSnapshot",
        "SharedStreamStatus",
    ],
)
def test_shared_diagnostic_types_are_exported_by_every_public_package(
    name: str,
) -> None:
    exported = getattr(client_query_cache, name)
    assert getattr(client_query_cache.synchronous, name) is exported
    assert getattr(client_query_cache.asynchronous, name) is exported
    assert name in client_query_cache.__all__


def test_cache_configuration_is_one_class_across_public_packages() -> None:
    exported = client_query_cache.CacheConfig
    assert client_query_cache.synchronous.CacheConfig is exported
    assert client_query_cache.asynchronous.CacheConfig is exported
    assert "CacheConfig" in client_query_cache.__all__


def test_owner_import_skips_worker_adapters() -> None:
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import sys

import client_query_cache

assert client_query_cache.SharedCacheServer is not None
assert "SharedCacheManager" in dir(client_query_cache)
assert "SharedCachedCollection" in dir(client_query_cache)
assert "SharedCachedDatabase" in dir(client_query_cache)
assert "client_query_cache._shared.adapters" not in sys.modules
assert "client_query_cache.asynchronous" not in sys.modules
from client_query_cache import (
    SharedCachedCollection,
    SharedCachedDatabase,
    SharedCacheManager,
)
from client_query_cache.synchronous import _shared

assert SharedCachedCollection is _shared.SharedCachedCollection
assert SharedCachedDatabase is _shared.SharedCachedDatabase
assert SharedCacheManager is _shared.SharedCacheManager
""",
        ],
        check=True,
    )


def test_missing_root_export_raises_attribute_error() -> None:
    assert not hasattr(client_query_cache, "NonexistentExport")


def test_root_exports_are_discoverable() -> None:
    assert set(client_query_cache.__all__) <= set(dir(client_query_cache))


def test_only_public_packages_have_public_module_names() -> None:
    modules = {
        module.name
        for module in pkgutil.walk_packages(
            client_query_cache.__path__, "client_query_cache."
        )
    }
    assert {
        name
        for name in modules
        if not any(part.startswith("_") for part in name.split("."))
    } == {
        "client_query_cache.asynchronous",
        "client_query_cache.otel",
        "client_query_cache.synchronous",
    }


@pytest.mark.parametrize(
    "module",
    [
        pytest.param(client_query_cache, id="root"),
        pytest.param(client_query_cache.synchronous, id="synchronous"),
        pytest.param(client_query_cache.asynchronous, id="asynchronous"),
        pytest.param(client_query_cache.otel, id="otel"),
    ],
)
def test_public_packages_define_only_exported_public_names(
    module: ModuleType,
) -> None:
    defined = {
        name
        for name, value in vars(module).items()
        if not name.startswith("_")
        and str(getattr(value, "__module__", "")).partition(".")[0]
        == "client_query_cache"
    }
    assert defined <= set(module.__all__)
