from __future__ import annotations

import datetime as dt
import time
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from bson.datetime_ms import DatetimeMS

from client_query_cache._core.keys import NamespaceId
from client_query_cache._core.selective_invalidation import (
    MAX_PROOF_PATHS,
    CollectionPolicies,
    partition_scalar,
    valid_dependency_path,
)
from client_query_cache._core.selective_projection import selective_projection
from client_query_cache._types import NonNegativeInt

if TYPE_CHECKING:
    from pymongo.errors import OperationFailure

    from client_query_cache._core.contracts import LocalCacheCore as CacheCore
    from client_query_cache._core.namespace_metadata import NamespaceMetadataCache

NONRESUMABLE_CHANGE_STREAM_ERROR_LABEL = "NonResumableChangeStreamError"
CHANGE_STREAM_HISTORY_LOST_CODE = 286

WRITE_OPERATION_TYPES = frozenset({"insert", "update", "replace", "delete"})

INDEX_OPERATION_TYPES = frozenset({"createIndexes", "dropIndexes"})

RELEVANT_OPERATION_TYPES = (
    WRITE_OPERATION_TYPES
    | INDEX_OPERATION_TYPES
    | frozenset({"drop", "dropDatabase", "rename", "create", "invalidate"})
)

CHANGE_STREAM_PROJECTION: Mapping[str, NonNegativeInt] = {
    "_id": 1,
    "operationType": 1,
    "ns": 1,
    "documentKey": 1,
    "to": 1,
    "clusterTime": 1,
    "wallTime": 1,
}


def build_change_stream_pipeline(
    *, enable_telemetry: bool = False, invalidation: CollectionPolicies | None = None
) -> list[Mapping[str, Any]]:
    projection: dict[str, Any] = {
        key: value
        for key, value in CHANGE_STREAM_PROJECTION.items()
        if enable_telemetry or key not in {"wallTime", "clusterTime"}
    }
    if invalidation:
        projection.update(selective_projection(invalidation))
    return [
        {"$match": {"operationType": {"$in": sorted(RELEVANT_OPERATION_TYPES)}}},
        {"$project": projection},
    ]


def _namespace_from_ns(ns: Mapping[str, Any]) -> NamespaceId:
    return NamespaceId(ns["db"], ns["coll"])


def _wall_time_seconds(value: dt.datetime | DatetimeMS) -> float:
    if isinstance(value, DatetimeMS):
        return int(value) / 1000.0
    if value.tzinfo is None:
        value = value.replace(tzinfo=dt.UTC)
    return value.timestamp()


def _record_invalidation(
    cache: CacheCore, database: str, event: Mapping[str, Any]
) -> None:
    cache.record_invalidation_applied(
        database, time.time() - _wall_time_seconds(event["wallTime"])
    )


def _route_write(cache: CacheCore, database: str, event: Mapping[str, Any]) -> None:
    namespace = _namespace_from_ns(event["ns"])
    if cache.has_namespace(namespace):
        if event["operationType"] == "insert" and "partition" in event:
            hint = event["partition"]
            partition = None
            if (
                isinstance(hint, Mapping)
                and "known" in hint
                and hint["known"] is True
                and "value" in hint
            ):
                partition = partition_scalar(hint["value"])
            cache.record_write(
                namespace, event["documentKey"]["_id"], partition=partition
            )
        elif event["operationType"] == "update" and "changes" in event:
            hint = event["changes"]
            paths = None
            if isinstance(hint, Mapping) and "known" in hint and hint["known"] is True:
                try:
                    candidate = hint["names"]
                except KeyError:
                    candidate = None
                if (
                    isinstance(candidate, list)
                    and len(candidate) <= MAX_PROOF_PATHS
                    and all(valid_dependency_path(path) for path in candidate)
                ):
                    paths = candidate
            cache.record_write(
                namespace, event["documentKey"]["_id"], changed_paths=paths
            )
        else:
            cache.record_write(namespace, event["documentKey"]["_id"])
        if cache.enable_telemetry:
            _record_invalidation(cache, database, event)


def _route_create(cache: CacheCore, database: str, event: Mapping[str, Any]) -> None:
    namespace = _namespace_from_ns(event["ns"])
    cache.invalidate_namespace_metadata_probe(namespace)
    if cache.has_namespace(namespace):
        cache.create_namespace(namespace)
        if cache.enable_telemetry:
            _record_invalidation(cache, database, event)


def _route_drop(cache: CacheCore, database: str, event: Mapping[str, Any]) -> None:
    namespace = _namespace_from_ns(event["ns"])
    cache.invalidate_namespace_metadata_probe(namespace)
    if cache.has_namespace(namespace):
        cache.drop_namespace(namespace)
        if cache.enable_telemetry:
            _record_invalidation(cache, database, event)


def _route_index_change(
    cache: CacheCore, database: str, event: Mapping[str, Any]
) -> None:
    namespace = _namespace_from_ns(event["ns"])
    if cache.has_namespace(namespace):
        cache.record_index_change(namespace)
        if cache.enable_telemetry:
            _record_invalidation(cache, database, event)


def _route_rename(cache: CacheCore, database: str, event: Mapping[str, Any]) -> None:
    source = _namespace_from_ns(event["ns"])
    destination = _namespace_from_ns(event["to"])
    cache.invalidate_namespace_metadata_probe(source)
    cache.invalidate_namespace_metadata_probe(destination)
    invalidated = False
    if cache.has_namespace(source):
        cache.drop_namespace(source)
        invalidated = True
    if destination.database == database and cache.has_namespace(destination):
        cache.clear_namespace(destination)
        invalidated = True
    if invalidated and cache.enable_telemetry:
        _record_invalidation(cache, database, event)


def _route_invalidate(
    cache: CacheCore, database: str, event: Mapping[str, Any]
) -> None:
    cache.invalidate_namespace_metadata_probes_for_database(database)
    cache.set_database_available(database, available=False)
    namespaces = cache.namespaces_for_database(database)
    for namespace in namespaces:
        cache.drop_namespace(namespace)
    if namespaces and cache.enable_telemetry:
        _record_invalidation(cache, database, event)


def clear_database(
    cache: CacheCore,
    database: str,
    *,
    metadata_cache: NamespaceMetadataCache[Any] | None = None,
) -> None:
    if metadata_cache is not None:
        metadata_cache.remove_database(database)
    cache.clear_database(database)
    cache.discard_lag_samples(database)


def route_change_event(
    cache: CacheCore,
    database: str,
    event: Mapping[str, Any],
    *,
    metadata_cache: NamespaceMetadataCache[Any] | None = None,
) -> bool:
    operation_type = event["operationType"]
    if operation_type in WRITE_OPERATION_TYPES:
        _route_write(cache, database, event)
        return False
    if operation_type in INDEX_OPERATION_TYPES:
        _route_index_change(cache, database, event)
        return False
    if operation_type == "create":
        _route_create(cache, database, event)
        if metadata_cache is not None:
            metadata_cache.remove(_namespace_from_ns(event["ns"]))
        return False
    if operation_type == "drop":
        _route_drop(cache, database, event)
        if metadata_cache is not None:
            metadata_cache.remove(_namespace_from_ns(event["ns"]))
        return False
    if operation_type == "rename":
        _route_rename(cache, database, event)
        if metadata_cache is not None:
            metadata_cache.remove(_namespace_from_ns(event["ns"]))
            metadata_cache.remove(_namespace_from_ns(event["to"]))
        return False
    if operation_type == "dropDatabase":
        _route_invalidate(cache, database, event)
        if metadata_cache is not None:
            metadata_cache.remove_database(database)
        return True
    _route_invalidate(cache, database, event)
    if metadata_cache is not None:
        metadata_cache.remove_database(database)
    return True


def is_unresumable_change_stream_error(error: OperationFailure) -> bool:
    return (
        error.has_error_label(NONRESUMABLE_CHANGE_STREAM_ERROR_LABEL)
        or error.code == CHANGE_STREAM_HISTORY_LOST_CODE
    )
