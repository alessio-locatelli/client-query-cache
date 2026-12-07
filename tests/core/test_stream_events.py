from __future__ import annotations

import datetime as dt
from typing import TYPE_CHECKING
from unittest.mock import ANY, Mock, call

import pytest
from pymongo.errors import OperationFailure

from client_query_cache import CacheConfig
from client_query_cache._core.entries import AdmissionOutcome
from client_query_cache._core.keys import NamespaceId
from client_query_cache._core.namespace_metadata import NamespaceMetadataCache
from client_query_cache._core.selective_invalidation import partition_scalar
from client_query_cache._core.stream_events import (
    CHANGE_STREAM_PROJECTION,
    INDEX_OPERATION_TYPES,
    RELEVANT_OPERATION_TYPES,
    WRITE_OPERATION_TYPES,
    build_change_stream_pipeline,
    is_unresumable_change_stream_error,
    route_change_event,
)
from client_query_cache._shared_index import LocalCacheCore as CacheCore
from client_query_cache._types import BsonDict

if TYPE_CHECKING:
    from collections.abc import Mapping

pytestmark = pytest.mark.unit

_WALL_TIME = dt.datetime(2024, 1, 1, tzinfo=dt.UTC)


def test_pipeline_matches_only_relevant_operation_types() -> None:
    pipeline = build_change_stream_pipeline(enable_telemetry=True)

    matched_types = set(pipeline[0]["$match"]["operationType"]["$in"])
    assert matched_types == RELEVANT_OPERATION_TYPES


@pytest.mark.parametrize("enable_telemetry", [False, True], ids=["disabled", "enabled"])
def test_pipeline_projects_every_routing_and_resume_field(
    *, enable_telemetry: bool
) -> None:
    pipeline = build_change_stream_pipeline(enable_telemetry=enable_telemetry)

    assert pipeline[1]["$project"] == {
        key: value
        for key, value in CHANGE_STREAM_PROJECTION.items()
        if enable_telemetry or key not in {"wallTime", "clusterTime"}
    }
    assert set(CHANGE_STREAM_PROJECTION) == {
        "_id",
        "operationType",
        "ns",
        "documentKey",
        "to",
        "clusterTime",
        "wallTime",
    }


def _projected_event_for(operation_type: str) -> BsonDict:
    event: BsonDict = {"operationType": operation_type, "wallTime": _WALL_TIME}
    if operation_type in WRITE_OPERATION_TYPES:
        event["ns"] = {"db": "db", "coll": "coll"}
        event["documentKey"] = {"_id": "doc-1"}
    elif operation_type in INDEX_OPERATION_TYPES or operation_type in {
        "create",
        "drop",
    }:
        event["ns"] = {"db": "db", "coll": "coll"}
    elif operation_type == "rename":
        event["ns"] = {"db": "db", "coll": "old_coll"}
        event["to"] = {"db": "db", "coll": "new_coll"}
    return event


@pytest.mark.parametrize("operation_type", sorted(RELEVANT_OPERATION_TYPES))
def test_every_relevant_operation_type_is_routed_without_a_full_document(
    operation_type: str,
) -> None:
    cache = Mock()
    cache.has_namespace.return_value = True
    cache.namespaces_for_database.return_value = [NamespaceId("db", "coll")]
    event = _projected_event_for(operation_type)
    assert "fullDocument" not in event
    assert "fullDocumentBeforeChange" not in event

    route_change_event(cache, "db", event)


def test_update_event_without_full_document_routes_invalidation_and_lag() -> None:
    cache = CacheCore(CacheConfig(enable_telemetry=True))
    namespace = NamespaceId("db", "coll")
    identity_capture = cache.begin_identity_admission(namespace, "doc-1")
    cache.admit_identity(identity_capture, "full", {"v": 1})
    event = {
        "_id": {"tok": "resume-1"},
        "operationType": "update",
        "ns": {"db": "db", "coll": "coll"},
        "documentKey": {"_id": "doc-1"},
        "wallTime": _WALL_TIME,
    }
    assert "fullDocument" not in event
    assert "fullDocumentBeforeChange" not in event

    route_change_event(cache, "db", event)

    assert cache.lookup_identity(namespace, "doc-1", "full").hit is False
    assert cache.stream_cost_snapshot("db").invalidations == 1


@pytest.mark.parametrize("operation_type", ["insert", "update", "replace", "delete"])
def test_write_events_record_a_write_against_the_document_identity(
    operation_type: str,
) -> None:
    cache = Mock()
    cache.has_namespace.return_value = True
    namespace = NamespaceId("db", "coll")
    event: Mapping[str, object] = {
        "operationType": operation_type,
        "ns": {"db": "db", "coll": "coll"},
        "documentKey": {"_id": "doc-1"},
        "wallTime": _WALL_TIME,
    }

    must_reopen = route_change_event(cache, "db", event)

    assert must_reopen is False
    cache.record_write.assert_called_once_with(namespace, "doc-1")


@pytest.mark.parametrize("operation_type", ["createIndexes", "dropIndexes"])
def test_index_events_record_an_index_change_against_the_namespace(
    operation_type: str,
) -> None:
    cache = Mock()
    cache.has_namespace.return_value = True
    namespace = NamespaceId("db", "coll")
    event: Mapping[str, object] = {
        "operationType": operation_type,
        "ns": {"db": "db", "coll": "coll"},
        "wallTime": _WALL_TIME,
    }

    must_reopen = route_change_event(cache, "db", event)

    assert must_reopen is False
    cache.record_index_change.assert_called_once_with(namespace)
    cache.record_write.assert_not_called()
    cache.clear_namespace.assert_not_called()


@pytest.mark.parametrize(
    ("event", "unused_method"),
    [
        pytest.param(
            {
                "operationType": "insert",
                "ns": {"db": "db", "coll": "coll"},
                "documentKey": {"_id": "doc-1"},
                "wallTime": _WALL_TIME,
            },
            "record_write",
            id="write",
        ),
        pytest.param(
            {
                "operationType": "create",
                "ns": {"db": "db", "coll": "coll"},
                "wallTime": _WALL_TIME,
            },
            "create_namespace",
            id="create",
        ),
        pytest.param(
            {
                "operationType": "drop",
                "ns": {"db": "db", "coll": "coll"},
                "wallTime": _WALL_TIME,
            },
            "drop_namespace",
            id="drop",
        ),
        pytest.param(
            {
                "operationType": "createIndexes",
                "ns": {"db": "db", "coll": "coll"},
                "wallTime": _WALL_TIME,
            },
            "record_index_change",
            id="createIndexes",
        ),
        pytest.param(
            {
                "operationType": "dropIndexes",
                "ns": {"db": "db", "coll": "coll"},
                "wallTime": _WALL_TIME,
            },
            "record_index_change",
            id="dropIndexes",
        ),
        pytest.param(
            {
                "operationType": "rename",
                "ns": {"db": "db", "coll": "old_coll"},
                "to": {"db": "db", "coll": "new_coll"},
                "wallTime": _WALL_TIME,
            },
            "clear_namespace",
            id="rename",
        ),
    ],
)
def test_event_for_an_untracked_namespace_does_not_touch_the_cache(
    event: Mapping[str, object], unused_method: str
) -> None:
    cache = Mock()
    cache.has_namespace.return_value = False

    must_reopen = route_change_event(cache, "db", event)

    assert must_reopen is False
    getattr(cache, unused_method).assert_not_called()
    operation_type = event["operationType"]
    if operation_type in {"create", "drop"}:
        cache.invalidate_namespace_metadata_probe.assert_called_once_with(
            NamespaceId("db", "coll")
        )
    elif operation_type == "rename":
        assert cache.invalidate_namespace_metadata_probe.call_args_list == [
            call(NamespaceId("db", "old_coll")),
            call(NamespaceId("db", "new_coll")),
        ]
    else:
        cache.invalidate_namespace_metadata_probe.assert_not_called()


@pytest.mark.parametrize(
    ("operation_type", "method_name"),
    [
        pytest.param("create", "create_namespace", id="create"),
        pytest.param("drop", "drop_namespace", id="drop"),
    ],
)
def test_event_for_a_tracked_namespace_updates_the_cache(
    operation_type: str, method_name: str
) -> None:
    cache = Mock()
    cache.has_namespace.return_value = True
    namespace = NamespaceId("db", "coll")
    event = {
        "operationType": operation_type,
        "ns": {"db": "db", "coll": "coll"},
        "wallTime": _WALL_TIME,
    }

    must_reopen = route_change_event(cache, "db", event)

    assert must_reopen is False
    getattr(cache, method_name).assert_called_once_with(namespace)


def test_rename_event_releases_the_source_and_clears_the_destination() -> None:
    cache = Mock()
    cache.has_namespace.return_value = True
    source = NamespaceId("db", "old_coll")
    destination = NamespaceId("db", "new_coll")
    event = {
        "operationType": "rename",
        "ns": {"db": "db", "coll": "old_coll"},
        "to": {"db": "db", "coll": "new_coll"},
        "wallTime": _WALL_TIME,
    }

    must_reopen = route_change_event(cache, "db", event)

    assert must_reopen is False
    cache.drop_namespace.assert_called_once_with(source)
    cache.clear_namespace.assert_called_once_with(destination)
    assert cache.invalidate_namespace_metadata_probe.call_args_list == [
        call(source),
        call(destination),
    ]


@pytest.mark.parametrize("operation_type", ["dropDatabase", "invalidate"])
def test_database_invalidation_clears_untracked_metadata_probes(
    operation_type: str,
) -> None:
    cache = Mock()
    cache.namespaces_for_database.return_value = []
    event = {"operationType": operation_type, "wallTime": _WALL_TIME}

    must_reopen = route_change_event(cache, "db", event)

    assert must_reopen is True
    cache.invalidate_namespace_metadata_probes_for_database.assert_called_once_with(
        "db"
    )
    cache.set_database_available.assert_called_once_with("db", available=False)


def test_rename_event_does_not_clear_a_destination_in_another_database() -> None:
    cache = Mock()
    cache.has_namespace.return_value = True
    source = NamespaceId("db", "old_coll")
    event = {
        "operationType": "rename",
        "ns": {"db": "db", "coll": "old_coll"},
        "to": {"db": "other_db", "coll": "new_coll"},
        "wallTime": _WALL_TIME,
    }

    must_reopen = route_change_event(cache, "db", event)

    assert must_reopen is False
    cache.drop_namespace.assert_called_once_with(source)


@pytest.mark.parametrize("operation_type", ["create", "drop"])
def test_collection_lifecycle_events_remove_negative_metadata(
    operation_type: str,
) -> None:
    metadata = NamespaceMetadataCache[str](2)
    namespace = NamespaceId("db", "coll")
    metadata.store(namespace, "ineligible")
    event = {
        "operationType": operation_type,
        "ns": {"db": namespace.database, "coll": namespace.collection},
        "wallTime": _WALL_TIME,
    }

    route_change_event(CacheCore(), namespace.database, event, metadata_cache=metadata)

    assert metadata.find(namespace) is None


def test_rename_event_removes_negative_metadata_for_both_names() -> None:
    metadata = NamespaceMetadataCache[str](3)
    source = NamespaceId("db", "source")
    destination = NamespaceId("db", "destination")
    unaffected = NamespaceId("db", "unaffected")
    for namespace in (source, destination, unaffected):
        metadata.store(namespace, "ineligible")

    route_change_event(
        CacheCore(),
        "db",
        {
            "operationType": "rename",
            "ns": {"db": source.database, "coll": source.collection},
            "to": {"db": destination.database, "coll": destination.collection},
            "wallTime": _WALL_TIME,
        },
        metadata_cache=metadata,
    )

    assert metadata.find(source) is None
    assert metadata.find(destination) is None
    assert metadata.find(unaffected) == "ineligible"


def test_database_invalidation_removes_negative_metadata_for_that_database() -> None:
    metadata = NamespaceMetadataCache[str](3)
    affected = NamespaceId("db", "view")
    unaffected = NamespaceId("other_db", "view")
    metadata.store(affected, "ineligible")
    metadata.store(unaffected, "ineligible")

    must_reopen = route_change_event(
        CacheCore(),
        "db",
        {"operationType": "invalidate", "wallTime": _WALL_TIME},
        metadata_cache=metadata,
    )

    assert must_reopen
    assert metadata.find(affected) is None
    assert metadata.find(unaffected) == "ineligible"


@pytest.mark.parametrize(
    "event",
    [
        pytest.param(
            {
                "operationType": "dropDatabase",
                "ns": {"db": "db"},
                "wallTime": _WALL_TIME,
            },
            id="drop-database",
        ),
        pytest.param(
            {"operationType": "invalidate", "wallTime": _WALL_TIME}, id="invalidate"
        ),
    ],
)
def test_database_wide_events_release_every_tracked_namespace_immediately(
    event: BsonDict,
) -> None:
    cache = Mock()
    first = NamespaceId("db", "first")
    second = NamespaceId("db", "second")
    cache.namespaces_for_database.return_value = [first, second]

    must_reopen = route_change_event(cache, "db", event)

    assert must_reopen is True
    assert cache.mock_calls == [
        call.invalidate_namespace_metadata_probes_for_database("db"),
        call.set_database_available("db", available=False),
        call.namespaces_for_database("db"),
        call.drop_namespace(first),
        call.drop_namespace(second),
        call.record_invalidation_applied("db", ANY),
    ]


def test_invalidate_with_no_cached_namespaces_records_no_lag_sample() -> None:
    cache = Mock()
    cache.namespaces_for_database.return_value = []
    event = {"operationType": "invalidate", "wallTime": _WALL_TIME}

    must_reopen = route_change_event(cache, "db", event)

    assert must_reopen is True
    cache.record_invalidation_applied.assert_not_called()


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        pytest.param(
            OperationFailure(
                "history lost",
                details={"errorLabels": ["NonResumableChangeStreamError"]},
            ),
            True,
            id="detected_by_label",
        ),
        pytest.param(
            OperationFailure("history lost", code=286), True, id="detected_by_code"
        ),
        pytest.param(OperationFailure("transient", code=1), False, id="resumable"),
    ],
)
def test_is_unresumable_change_stream_error(
    error: OperationFailure, expected: bool
) -> None:
    assert is_unresumable_change_stream_error(error) is expected


def test_write_event_invalidates_document_and_namespace_guarded_entries() -> None:
    cache = CacheCore()
    namespace = NamespaceId("db", "coll")
    identity_capture = cache.begin_identity_admission(namespace, "doc-1")
    cache.admit_identity(identity_capture, "full", {"v": 1})
    namespace_capture = cache.capture_namespace_generation(namespace)
    cache.admit_namespace(namespace_capture, "query-shape", [{"v": 1}])
    assert cache.lookup_identity(namespace, "doc-1", "full").hit is True
    assert cache.lookup_namespace(namespace, "query-shape").hit is True

    event = {
        "operationType": "update",
        "ns": {"db": "db", "coll": "coll"},
        "documentKey": {"_id": "doc-1"},
        "wallTime": _WALL_TIME,
    }
    route_change_event(cache, "db", event)

    assert cache.lookup_identity(namespace, "doc-1", "full").hit is False
    assert cache.lookup_namespace(namespace, "query-shape").hit is False


@pytest.mark.parametrize("operation_type", ["createIndexes", "dropIndexes"])
def test_index_event_advances_index_generation_without_touching_document_cache(
    operation_type: str,
) -> None:
    cache = CacheCore()
    namespace = NamespaceId("db", "coll")
    identity_capture = cache.begin_identity_admission(namespace, "doc-1")
    cache.admit_identity(identity_capture, "full", {"v": 1})
    namespace_capture = cache.capture_namespace_generation(namespace)
    cache.admit_namespace(namespace_capture, "query-shape", [{"v": 1}])
    generation_before = cache.current_index_generation(namespace)

    event = {
        "operationType": operation_type,
        "ns": {"db": "db", "coll": "coll"},
        "wallTime": _WALL_TIME,
    }
    must_reopen = route_change_event(cache, "db", event)

    assert must_reopen is False
    assert cache.current_index_generation(namespace) == generation_before + 1
    assert cache.lookup_identity(namespace, "doc-1", "full").hit is True
    assert cache.lookup_namespace(namespace, "query-shape").hit is False
    assert (
        cache.admit_namespace(namespace_capture, "query-shape", [{"v": 2}])
        is AdmissionOutcome.DECLINED_STALE
    )


@pytest.mark.parametrize(
    "event",
    [
        pytest.param(
            {
                "operationType": "createIndexes",
                "ns": {"db": "db", "coll": "coll"},
                "wallTime": _WALL_TIME,
            },
            id="index",
        ),
        pytest.param(
            {
                "operationType": "insert",
                "ns": {"db": "db", "coll": "coll"},
                "documentKey": {"_id": "doc-1"},
                "wallTime": _WALL_TIME,
            },
            id="write",
        ),
    ],
)
def test_event_for_an_untracked_namespace_does_not_grow_cache_core_state(
    event: BsonDict,
) -> None:
    cache = CacheCore()

    route_change_event(cache, "db", event)

    assert cache.has_namespace(NamespaceId("db", "coll")) is False


def test_drop_event_invalidates_identity_guarded_entries_via_epoch() -> None:
    cache = CacheCore()
    namespace = NamespaceId("db", "coll")
    identity_capture = cache.begin_identity_admission(namespace, "doc-1")
    cache.admit_identity(identity_capture, "full", {"v": 1})
    assert cache.lookup_identity(namespace, "doc-1", "full").hit is True

    event = {
        "operationType": "drop",
        "ns": {"db": "db", "coll": "coll"},
        "wallTime": _WALL_TIME,
    }
    route_change_event(cache, "db", event)

    assert cache.lookup_identity(namespace, "doc-1", "full").hit is False


def test_create_event_reclaims_entries_cached_before_the_namespace_existed() -> None:
    cache = CacheCore(CacheConfig(enable_telemetry=True))
    namespace = NamespaceId("db", "coll")
    namespace_capture = cache.capture_namespace_generation(namespace)
    cache.admit_namespace(namespace_capture, "missing-doc", None)
    assert cache.lookup_namespace(namespace, "missing-doc").hit is True
    assert cache.snapshot().entry_count == 1

    event = {
        "operationType": "create",
        "ns": {"db": "db", "coll": "coll"},
        "wallTime": _WALL_TIME,
    }
    route_change_event(cache, "db", event)

    assert cache.lookup_namespace(namespace, "missing-doc").hit is False
    after = cache.snapshot()
    assert after.entry_count == 0
    assert after.used_bytes == 0


def test_invalidate_clears_a_namespace_that_never_produced_an_event() -> None:
    cache = CacheCore()
    namespace = NamespaceId("db", "never_written")
    other_database_namespace = NamespaceId("other_db", "coll")
    namespace_capture = cache.capture_namespace_generation(namespace)
    cache.admit_namespace(namespace_capture, "missing-doc", None)
    other_capture = cache.capture_namespace_generation(other_database_namespace)
    cache.admit_namespace(other_capture, "missing-doc", None)
    assert cache.lookup_namespace(namespace, "missing-doc").hit is True

    event = {"operationType": "invalidate", "wallTime": _WALL_TIME}
    must_reopen = route_change_event(cache, "db", event)

    assert must_reopen is True
    assert cache.lookup_namespace(namespace, "missing-doc").hit is False
    assert cache.lookup_namespace(other_database_namespace, "missing-doc").hit is True


def test_rename_to_another_database_does_not_clear_that_databases_cache() -> None:
    cache = CacheCore()
    source = NamespaceId("db", "old_coll")
    destination = NamespaceId("other_db", "new_coll")
    source_capture = cache.capture_namespace_generation(source)
    cache.admit_namespace(source_capture, "query", [1])
    destination_capture = cache.capture_namespace_generation(destination)
    cache.admit_namespace(destination_capture, "query", [1])
    assert cache.lookup_namespace(destination, "query").hit is True

    event = {
        "operationType": "rename",
        "ns": {"db": "db", "coll": "old_coll"},
        "to": {"db": "other_db", "coll": "new_coll"},
        "wallTime": _WALL_TIME,
    }
    route_change_event(cache, "db", event)

    assert cache.lookup_namespace(source, "query").hit is False
    assert cache.lookup_namespace(destination, "query").hit is True


@pytest.mark.parametrize("operation_type", sorted(RELEVANT_OPERATION_TYPES))
def test_disabled_routing_needs_no_timestamp_or_measurement_clock(
    operation_type: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cache = Mock()
    cache.enable_telemetry = False
    cache.has_namespace.return_value = True
    cache.namespaces_for_database.return_value = [NamespaceId("db", "coll")]
    event = _projected_event_for(operation_type)
    event.pop("wallTime")
    clock = Mock(side_effect=AssertionError("disabled routing read a diagnostic clock"))
    monkeypatch.setattr(
        "client_query_cache._core.stream_events.time", Mock(time=clock, monotonic=clock)
    )
    cache.record_invalidation_applied.side_effect = AssertionError(
        "disabled routing recorded a sample"
    )
    route_change_event(cache, "db", event)
    assert clock.call_count == 0
    cache.record_invalidation_applied.assert_not_called()


@pytest.mark.parametrize(
    ("operation", "hint", "keyword", "expected"),
    [
        pytest.param(
            "insert",
            {"known": True, "value": 99},
            "partition",
            partition_scalar(99),
            id="known-partition",
        ),
        pytest.param(
            "insert",
            {"known": True, "value": 42.0},
            "partition",
            None,
            id="uncertain-numeric",
        ),
        pytest.param(
            "insert", {"known": True}, "partition", None, id="missing-partition"
        ),
        pytest.param(
            "insert", {"known": False}, "partition", None, id="unknown-partition"
        ),
        pytest.param("insert", None, "partition", None, id="malformed-partition"),
        pytest.param(
            "update",
            {"known": True, "names": ["views"]},
            "changed_paths",
            ["views"],
            id="known-update",
        ),
        pytest.param(
            "update",
            {"known": True, "names": []},
            "changed_paths",
            [],
            id="empty-update",
        ),
        pytest.param(
            "update", {"known": True}, "changed_paths", None, id="missing-names"
        ),
        pytest.param(
            "update",
            {"known": True, "names": ["array.0"]},
            "changed_paths",
            None,
            id="ambiguous-path",
        ),
        pytest.param(
            "update",
            {"known": True, "names": ["a"] * 33},
            "changed_paths",
            None,
            id="name-overflow",
        ),
        pytest.param("update", None, "changed_paths", None, id="malformed-update"),
    ],
)
def test_selective_hint_routing_falls_back_for_uncertain_payloads(
    operation: str,
    hint: object,
    keyword: str,
    expected: object,
) -> None:
    cache = Mock()
    cache.enable_telemetry = False
    cache.has_namespace.return_value = True
    event = _projected_event_for(operation)
    event["partition" if operation == "insert" else "changes"] = hint
    assert not route_change_event(cache, "db", event)
    cache.record_write.assert_called_once_with(
        NamespaceId("db", "coll"), "doc-1", **{keyword: expected}
    )
