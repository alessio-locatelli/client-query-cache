from __future__ import annotations

from typing import TYPE_CHECKING, Literal
from unittest.mock import patch

import pytest
from pymongo import MongoClient
from pymongo.errors import OperationFailure
from pymongo.synchronous.cursor import Cursor

from client_query_cache import BypassReason
from client_query_cache._types import BsonDict

if TYPE_CHECKING:
    from collections.abc import Iterator

    from faker import Faker

    from client_query_cache.synchronous._collection import CachedCollection
    from client_query_cache.synchronous._manager import CacheManager
    from tests.conftest import DatabaseName, MongoDbUri
    from tests.stream_helpers import StreamBarrier

pytestmark = pytest.mark.integration

ReadMethod = Literal[
    "find_one",
    "find",
    "aggregate",
    "count_documents",
    "estimated_document_count",
    "distinct",
]
READ_METHODS = (
    "find_one",
    "find",
    "aggregate",
    "count_documents",
    "estimated_document_count",
    "distinct",
)
CollectionKind = Literal["collection", "timeseries", "system", "absent"]


@pytest.fixture
def collection(
    cache_manager: CacheManager[BsonDict],
    cached_database_name: DatabaseName,
    faker: Faker,
    request: pytest.FixtureRequest,
) -> Iterator[CachedCollection[BsonDict]]:
    database = cache_manager[cached_database_name]
    kind: CollectionKind = request.param if hasattr(request, "param") else "timeseries"
    name = "system.js" if kind == "system" else faker.pystr()
    if kind != "absent":
        create_collection(database[name], kind)
    yield database[name]
    database.raw.client.drop_database(database.name)


@pytest.fixture
def independent_writer(
    mongodb_uri: MongoDbUri,
) -> Iterator[MongoClient[BsonDict]]:
    with MongoClient[BsonDict](mongodb_uri) as client:
        yield client


def create_collection(
    collection: CachedCollection[BsonDict], kind: CollectionKind
) -> None:
    if kind == "timeseries":
        collection.database.raw.create_collection(
            collection.name, timeseries={"timeField": "timestamp"}
        )
    else:
        collection.database.raw.create_collection(collection.name)


@pytest.fixture
def measurement(faker: Faker) -> BsonDict:
    return {
        "_id": faker.pystr(),
        "timestamp": faker.date_time().replace(microsecond=0),
        "value": faker.pyint(),
    }


def read(
    collection: CachedCollection[BsonDict],
    method: ReadMethod,
    identity: object,
) -> object:
    match method:
        case "find_one":
            return collection.find_one({"_id": identity})
        case "find":
            return list(collection.find({}))
        case "aggregate":
            return collection.aggregate([{"$match": {}}]).to_list()
        case "count_documents":
            return collection.count_documents({})
        case "estimated_document_count":
            return collection.estimated_document_count()
        case _:
            return collection.distinct("value")


@pytest.mark.parametrize("method", READ_METHODS, ids=READ_METHODS)
@pytest.mark.parametrize(
    "collection", ["timeseries", "system"], indirect=True, ids=["timeseries", "system"]
)
@pytest.mark.parametrize("cache_manager", [True], indirect=True, ids=["telemetry"])
def test_unwatched_collection_reads_bypass_with_healthy_stream(
    collection: CachedCollection[BsonDict],
    measurement: BsonDict,
    method: ReadMethod,
    independent_writer: MongoClient[BsonDict],
    request: pytest.FixtureRequest,
) -> None:
    cache = collection.database.manager._cache
    before = cache.snapshot()
    first = read(collection, method, measurement["_id"])
    assert cache.is_database_available(collection.database.name)
    assert read(collection, method, measurement["_id"]) == first
    independent_writer[collection.database.name][collection.name].insert_one(
        measurement
    )
    after_write = read(collection, method, measurement["_id"])
    assert after_write != first
    assert read(collection, method, measurement["_id"]) == after_write
    after = cache.snapshot()
    assert after.hits == before.hits
    assert after.entry_count == before.entry_count
    assert after.bypasses - before.bypasses == 4
    expected_reason = {
        "timeseries": BypassReason.TIME_SERIES_COLLECTION,
        "system": BypassReason.SYSTEM_COLLECTION,
    }[request.node.callspec.params["collection"]]
    assert (
        next(
            record.count
            for record in after.bypass_reasons
            if record.reason is expected_reason
        )
        == 4
    )


@pytest.mark.parametrize(
    "with_options", [False, True], ids=["type-bypass", "options-bypass"]
)
@pytest.mark.parametrize("method", READ_METHODS, ids=READ_METHODS)
def test_timeseries_delegation_preserves_options_and_errors(
    collection: CachedCollection[BsonDict],
    method: ReadMethod,
    faker: Faker,
    with_options: bool,
) -> None:
    arguments = {
        "find_one": ({},),
        "find": ({},),
        "aggregate": ([],),
        "count_documents": ({},),
        "estimated_document_count": (),
        "distinct": ("value",),
    }[method]
    options = {"comment": faker.sentence()} if with_options else {}
    expected_error = OperationFailure(faker.sentence())
    with (
        patch.object(
            Cursor if method == "find" else type(collection.raw),
            "_send_message" if method == "find" else method,
            autospec=True,
            side_effect=expected_error,
        ) as operation,
        pytest.raises(OperationFailure) as raised,
    ):
        (
            getattr(collection, method)(*arguments, **options).to_list()
            if method == "find"
            else getattr(collection, method)(*arguments, **options)
        )
    assert raised.value is expected_error
    try:
        actual_comment = (
            operation.call_args.args[0]._comment
            if method == "find"
            else operation.call_args.kwargs["comment"]
        )
    except KeyError:
        actual_comment = None
    try:
        expected_comment = options["comment"]
    except KeyError:
        expected_comment = None
    assert actual_comment == expected_comment


@pytest.mark.parametrize(
    "collection",
    ["collection", "timeseries", "system", "absent"],
    indirect=True,
    ids=["ordinary", "timeseries", "system", "absent"],
)
@pytest.mark.parametrize("cache_manager", [True], indirect=True, ids=["telemetry"])
def test_collection_metadata_probe_counts(
    collection: CachedCollection[BsonDict],
    measurement: BsonDict,
    request: pytest.FixtureRequest,
) -> None:
    database_type = type(collection.database.raw)
    with patch.object(
        database_type,
        "list_collections",
        autospec=True,
        side_effect=database_type.list_collections,
    ) as probe:
        for _ in range(3):
            collection.find_one({"_id": measurement["_id"]})
    kind = request.node.callspec.params["collection"]
    assert (
        probe.call_count
        == {"collection": 1, "timeseries": 1, "system": 0, "absent": 3}[kind]
    )
    snapshot = collection.database.manager.snapshot()
    assert snapshot.hits == (2 if kind == "collection" else 0)
    expected_reason = {
        "collection": None,
        "timeseries": BypassReason.TIME_SERIES_COLLECTION,
        "system": BypassReason.SYSTEM_COLLECTION,
        "absent": BypassReason.MISSING_COLLECTION,
    }[kind]
    assert snapshot.bypasses == (0 if kind == "collection" else 3)
    assert {
        record.reason: record.count
        for record in snapshot.bypass_reasons
        if record.count
    } == ({} if expected_reason is None else {expected_reason: 3})


@pytest.mark.parametrize(
    "collection",
    ["absent", "collection"],
    indirect=True,
    ids=["initially-absent", "after-drop"],
)
@pytest.mark.parametrize(
    "replacement", ["timeseries", "collection"], ids=["to-timeseries", "to-ordinary"]
)
@pytest.mark.parametrize("cache_manager", [True], indirect=True, ids=["telemetry"])
def test_collection_type_is_rechecked_after_absence(
    collection: CachedCollection[BsonDict],
    measurement: BsonDict,
    replacement: CollectionKind,
    request: pytest.FixtureRequest,
    stream_barrier: StreamBarrier,
) -> None:
    cache = collection.database.manager._cache
    if request.node.callspec.params["collection"] == "collection":
        collection.raw.insert_one(measurement)
        assert collection.find_one({"_id": measurement["_id"]}) == measurement
        collection.database.raw.drop_collection(collection.name)
        stream_barrier.wait(collection.raw.database)
    assert collection.find_one({"_id": measurement["_id"]}) is None
    assert collection.find_one({"_id": measurement["_id"]}) is None
    assert cache.snapshot().entry_count == 0
    assert (
        next(
            record.count
            for record in cache.snapshot().bypass_reasons
            if record.reason is BypassReason.MISSING_COLLECTION
        )
        == 2
    )
    create_collection(collection, replacement)
    collection.raw.insert_one(measurement)
    if replacement == "collection":
        # Wait for both the create and insert events before priming a cache hit.
        stream_barrier.wait(collection.raw.database)
    assert collection.find_one({"_id": measurement["_id"]}) == measurement
    before = cache.snapshot()
    assert collection.find_one({"_id": measurement["_id"]}) == measurement
    after = cache.snapshot()
    assert after.hits - before.hits == (1 if replacement == "collection" else 0)
    assert after.entry_count == (1 if replacement == "collection" else 0)


@pytest.mark.parametrize(
    "creation",
    ["explicit", "implicit", "rename"],
    ids=["explicit", "implicit", "rename"],
)
@pytest.mark.parametrize("cache_manager", [True], indirect=True, ids=["telemetry"])
def test_timeseries_replacement_resumes_caching(
    collection: CachedCollection[BsonDict],
    measurement: BsonDict,
    creation: Literal["explicit", "implicit", "rename"],
    stream_barrier: StreamBarrier,
) -> None:
    cache = collection.database.manager._cache
    query = {"_id": measurement["_id"]}
    assert collection.find_one(query) is None
    assert any(
        record.reason is BypassReason.TIME_SERIES_COLLECTION and record.count == 1
        for record in cache.snapshot().bypass_reasons
    )

    collection.raw.drop()
    if creation == "rename":
        source = collection.raw.database["replacement"]
        source.insert_one(measurement)
        source.rename(collection.name)
    else:
        if creation == "explicit":
            create_collection(collection, "collection")
        collection.raw.insert_one(measurement)
    stream_barrier.wait(collection.raw.database)

    assert collection.find_one(query) == measurement
    assert cache.snapshot().hits == 0
    assert collection.find_one(query) == measurement
    assert cache.snapshot().hits == 1


@pytest.mark.parametrize("collection", ["collection"], indirect=True, ids=["ordinary"])
@pytest.mark.parametrize("cache_manager", [True], indirect=True, ids=["telemetry"])
def test_replacing_cached_collection_with_timeseries_bypasses(
    collection: CachedCollection[BsonDict],
    measurement: BsonDict,
    stream_barrier: StreamBarrier,
) -> None:
    cache = collection.database.manager._cache
    original = {"_id": measurement["_id"]}
    collection.raw.insert_one(original)
    assert collection.find_one(original) == original
    assert collection.find_one(original) == original
    assert cache.snapshot().hits == 1

    collection.raw.drop()
    create_collection(collection, "timeseries")
    collection.raw.insert_one(measurement)
    stream_barrier.wait(collection.raw.database)

    assert collection.find_one(original) == measurement
    assert collection.find_one(original) == measurement
    after = cache.snapshot()
    assert after.hits == 1
    assert after.entry_count == 0
    assert any(
        record.reason is BypassReason.TIME_SERIES_COLLECTION and record.count == 2
        for record in after.bypass_reasons
    )
