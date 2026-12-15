from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from client_query_cache import CacheClosedError, CacheConfig
from client_query_cache._core.entries import AdmissionOutcome
from client_query_cache._core.keys import NamespaceId
from client_query_cache._shared_index import LocalCacheCore as CacheCore
from tests.lifecycle_helpers import is_closed

if TYPE_CHECKING:
    from collections.abc import Callable

pytestmark = pytest.mark.unit


def test_close_transitions_to_closed_and_releases_storage(
    namespace: NamespaceId,
) -> None:
    core = CacheCore(CacheConfig(enable_telemetry=True))
    capture = core.begin_identity_admission(namespace, "doc-1")
    core.admit_identity(capture, "full", {"v": 1})

    core.close()

    assert is_closed(core)
    snapshot = core.snapshot()
    assert snapshot.used_bytes == 0
    assert snapshot.entry_count == 0


def test_close_is_idempotent() -> None:
    core = CacheCore(CacheConfig(enable_telemetry=True))
    core.close()
    core.close()
    assert is_closed(core)


@pytest.mark.parametrize(
    "invoke",
    [
        pytest.param(
            lambda core, namespace: core.begin_identity_admission(namespace, "doc-1"),
            id="begin_identity_admission",
        ),
        pytest.param(
            lambda core, namespace: core.lookup_identity(namespace, "doc-1", "full"),
            id="lookup_identity",
        ),
    ],
)
def test_operation_after_close_raises_cache_closed_error(
    namespace: NamespaceId,
    invoke: Callable[[CacheCore, NamespaceId], object],
) -> None:
    core = CacheCore()
    core.close()
    with pytest.raises(CacheClosedError):
        invoke(core, namespace)


def test_admit_identity_after_close_raises_cache_closed_error(
    namespace: NamespaceId,
) -> None:
    core = CacheCore()
    capture = core.begin_identity_admission(namespace, "doc-1")
    core.close()

    with pytest.raises(CacheClosedError):
        core.admit_identity(capture, "full", {"v": 1})


def test_releasing_a_capture_after_close_does_not_recreate_namespace_state(
    namespace: NamespaceId,
) -> None:
    core = CacheCore()
    capture = core.begin_identity_admission(namespace, "doc-1")
    core.close()

    capture.release()

    assert not core.has_namespace(namespace)


def test_database_namespace_lookup_lists_only_that_database(
    namespace: NamespaceId,
) -> None:
    core = CacheCore()
    other_namespace = NamespaceId("other_database", namespace.collection)
    core.capture_namespace_generation(namespace)
    core.capture_namespace_generation(other_namespace)

    assert core.namespaces_for_database(namespace.database) == [namespace]


def test_close_releases_database_namespace_index(namespace: NamespaceId) -> None:
    core = CacheCore()
    core.capture_namespace_generation(namespace)

    core.close()

    assert core.namespaces_for_database(namespace.database) == []


def test_clearing_a_database_clears_only_its_namespaces(
    namespace: NamespaceId,
) -> None:
    core = CacheCore()
    sibling = NamespaceId(namespace.database, "sibling")
    other = NamespaceId("other_database", namespace.collection)
    for cached in (namespace, sibling, other):
        core.admit_identity(
            core.begin_identity_admission(cached, "doc-1"), "full", {"v": 1}
        )
    pending = core.begin_identity_admission(namespace, "doc-2")

    core.clear_database(namespace.database)

    assert not core.lookup_identity(namespace, "doc-1", "full").hit
    assert not core.lookup_identity(sibling, "doc-1", "full").hit
    assert core.lookup_identity(other, "doc-1", "full").hit
    assert core.admit_identity(pending, "full", {"v": 2}) is (
        AdmissionOutcome.DECLINED_STALE
    )
    assert core.namespaces_for_database(namespace.database) == [namespace, sibling]


def test_clearing_a_closed_database_is_a_no_op(namespace: NamespaceId) -> None:
    core = CacheCore()
    core.capture_namespace_generation(namespace)
    core.close()

    core.clear_database(namespace.database)

    assert core.namespaces_for_database(namespace.database) == []
