from __future__ import annotations

import asyncio
import multiprocessing
import time
from contextlib import AsyncExitStack
from typing import TYPE_CHECKING, Any, Literal, cast

import pytest
from pymongo import AsyncMongoClient, MongoClient

from client_query_cache import (
    SelectiveInvalidation,
    SharedCacheConfig,
    SharedCacheManager,
    SharedCacheServer,
)
from client_query_cache._types import BsonDict
from client_query_cache.asynchronous import (
    SharedCacheManager as AsyncSharedCacheManager,
)
from development.benchmarks.stream_cost.multiprocess_run import reclaim_workers
from tests.cursor_helpers import advance, close_cursor, materialize, resolved
from tests.polling import wait_until, wait_until_async
from tests.shared_cache.conftest import ReadCommands

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from collections.abc import Set as AbstractSet
    from multiprocessing.connection import Connection
    from multiprocessing.process import BaseProcess

    from faker import Faker
    from pymongo.synchronous.collection import Collection

    from client_query_cache import SharedCachedCollection
    from client_query_cache._server import SharedCacheConnection
    from client_query_cache._types import NonNegativeInt
    from client_query_cache.asynchronous import (
        SharedCachedCollection as AsyncSharedCachedCollection,
    )
    from tests.conftest import DatabaseName, MongoDbUri
    from tests.cursor_helpers import ReadCursor

    type View = SharedCachedCollection[BsonDict] | AsyncSharedCachedCollection[BsonDict]

pytestmark = pytest.mark.integration

type Model = Literal["sync", "async"]
type Read = Literal["feed", "count", "hinted-count", "range-count"]

_POSTS = "posts"
_BARRIER = "barrier"
_AUTHOR = 42
_OTHER_AUTHOR = 99
_POLICY = SelectiveInvalidation(
    insert_partition_field="author_id", update_dependencies_for_counts=True
)
_READS: tuple[Read, ...] = ("feed", "count", "hinted-count", "range-count")
_PARTITIONED: frozenset[Read] = frozenset({"feed", "count", "hinted-count"})
_FILTER: BsonDict = {"author_id": _AUTHOR}
_COUNTS: dict[str, tuple[BsonDict, bool]] = {
    "count": (_FILTER, False),
    "hinted-count": (_FILTER, True),
    "range-count": ({"author_id": {"$lte": _AUTHOR}}, False),
    "barrier": ({}, False),
}


async def _read(view: View, read: Read | Literal["barrier"]) -> object:
    if read == "feed":
        return await materialize(view.find(_FILTER).sort("_id"))
    filter_document, hinted = _COUNTS[read]
    if hinted:
        return await resolved(view.count_documents(filter_document, hint="_id_"))
    return await resolved(view.count_documents(filter_document))


async def _attached(*views: View) -> bool:
    for view in views:
        if await resolved(view._cache_ineligibility_reason()) is not None:
            return False
    return (
        await resolved(views[0]._shared._endpoint.request({"op": "observe"}))
        is not None
    )


async def _serve(
    pipe: Connection,
    uri: str,
    connection: SharedCacheConnection,
    database: str,
    model: Model,
) -> None:
    commands = ReadCommands()
    async with AsyncExitStack() as stack:
        if model == "sync":
            client = stack.enter_context(
                MongoClient[Any](uri, event_listeners=[commands])
            )
            manager = stack.enter_context(SharedCacheManager(client, connection))
            views: tuple[View, View] = (
                manager[database][_POSTS],
                manager[database][_BARRIER],
            )
        else:
            async_client = await stack.enter_async_context(
                AsyncMongoClient[Any](uri, event_listeners=[commands])
            )
            async_manager = await stack.enter_async_context(
                AsyncSharedCacheManager(async_client, connection)
            )
            views = (
                async_manager[database][_POSTS],
                async_manager[database][_BARRIER],
            )
        posts, barrier = views
        cursor: ReadCursor[Any] | None = None
        pipe.send("ready")
        while (operation := pipe.recv()) != "stop":
            before = commands.count
            value: object = None
            if operation == "ready":
                await wait_until_async(lambda: _attached(posts, barrier))
            elif operation == "open":
                cursor = posts.find(_FILTER).sort("_id")
                value = await advance(cursor)
            elif operation == "finish":
                assert cursor is not None
                value = await materialize(cursor)
            elif operation == "close":
                assert cursor is not None
                await close_cursor(cursor)
            else:
                value = await _read(
                    barrier if operation == "barrier" else posts, operation
                )
            assert await resolved(posts._shared._endpoint.request({"op": "observe"}))
            pipe.send((value, commands.count - before))


def _worker(
    pipe: Connection,
    uri: str,
    connection: SharedCacheConnection,
    database: str,
    model: Model,
) -> None:
    with pipe:
        asyncio.run(_serve(pipe, uri, connection, database, model))


class Worker:
    __slots__ = ("_pipe",)

    def __init__(self, pipe: Connection) -> None:
        self._pipe = pipe

    def run(self, operation: str) -> tuple[object, NonNegativeInt]:
        self._pipe.send(operation)
        assert self._pipe.poll(20)
        return cast("tuple[object, NonNegativeInt]", self._pipe.recv())

    def hit(self, operation: str) -> object:
        value, reads = self.run(operation)
        assert reads == 0, operation
        return value

    def miss(self, operation: str) -> object:
        value, reads = self.run(operation)
        assert reads > 0, operation
        return value


@pytest.fixture
def posts(
    client: MongoClient[BsonDict], cached_database_name: DatabaseName, faker: Faker
) -> Iterator[Collection[BsonDict]]:
    database = client[cached_database_name]
    database[_POSTS].insert_many(
        [
            {"_id": 1, "author_id": _AUTHOR, "tags": [faker.word()]},
            {"_id": 2, "author_id": _OTHER_AUTHOR},
            {"_id": 3, "author_id": _AUTHOR},
        ]
    )
    database[_BARRIER].insert_one({"_id": 0})
    yield database[_POSTS]
    client.drop_database(cached_database_name)


@pytest.fixture
def client(mongodb_uri: MongoDbUri) -> Iterator[MongoClient[BsonDict]]:
    with MongoClient[BsonDict](mongodb_uri) as client:
        yield client


@pytest.fixture
def server(
    mongodb_uri: MongoDbUri, posts: Collection[BsonDict]
) -> Iterator[SharedCacheServer]:
    database = posts.database.name
    with SharedCacheServer(
        mongodb_uri,
        (database,),
        config=SharedCacheConfig(enable_telemetry=True),
        invalidation={(database, _POSTS): _POLICY},
    ) as server:
        yield server


@pytest.fixture(params=[("sync", "async"), ("async", "sync")], ids=("sync", "async"))
def workers(
    request: pytest.FixtureRequest,
    server: SharedCacheServer,
    mongodb_uri: MongoDbUri,
    posts: Collection[BsonDict],
) -> Iterator[tuple[Worker, Worker]]:
    processes: list[BaseProcess] = []
    pipes: list[Connection] = []
    context = multiprocessing.get_context("spawn")
    try:
        for model in request.param:
            parent, child = context.Pipe()
            pipes.append(parent)
            process = context.Process(
                target=_worker,
                args=(
                    child,
                    mongodb_uri,
                    server.connection,
                    posts.database.name,
                    model,
                ),
            )
            process.start()
            child.close()
            processes.append(process)
            assert parent.poll(20)
            assert parent.recv() == "ready"
        admitting, serving = Worker(pipes[0]), Worker(pipes[1])
        admitting.run("ready")
        serving.run("ready")
        yield admitting, serving
        for pipe in pipes:
            pipe.send("stop")
    finally:
        reclaim_workers(tuple(processes), time.monotonic() + 10, graceful=True)
        for pipe in pipes:
            pipe.close()
    assert [worker.exitcode for worker in processes] == [0, 0]


def _truth(posts: Collection[BsonDict], read: Read) -> object:
    if read == "feed":
        return list(posts.find(_FILTER).sort("_id"))
    return posts.count_documents(_COUNTS[read][0])


def _shared(workers: tuple[Worker, Worker], posts: Collection[BsonDict]) -> None:
    admitting, serving = workers
    for read in _READS:
        assert admitting.miss(read) == _truth(posts, read)
        assert serving.hit(read) == _truth(posts, read)


def _barrier(serving: Worker, posts: Collection[BsonDict]) -> None:
    serving.run("barrier")
    serving.hit("barrier")
    posts.database[_BARRIER].insert_one({})

    def processed() -> bool:
        _value, reads = serving.run("barrier")
        return reads > 0

    wait_until(processed)


def _insert(author: object) -> Callable[[Collection[BsonDict]], object]:
    return lambda posts: posts.insert_one({"author_id": author})


def _update(change: BsonDict) -> Callable[[Collection[BsonDict]], object]:
    return lambda posts: posts.update_one({"_id": 1}, change)


@pytest.mark.parametrize(
    ("write", "retained"),
    [
        (_insert(_OTHER_AUTHOR), _PARTITIONED),
        (_update({"$inc": {"views": 1}}), {"count", "range-count"}),
        (_insert(_AUTHOR), set()),
        (_insert(float(_AUTHOR)), set()),
        (_update({"$set": {"author_id": _OTHER_AUTHOR}}), set()),
        (_update({"$unset": {"tags.0": ""}}), set()),
        (
            lambda posts: posts.replace_one({"_id": 1}, {"author_id": _AUTHOR}),
            set(),
        ),
        (lambda posts: posts.delete_one({"_id": 1}), set()),
    ],
    ids=(
        "unrelated-insert",
        "unrelated-update",
        "matching-insert",
        "unproved-insert",
        "relevant-update",
        "unproved-update",
        "replacement",
        "deletion",
    ),
)
def test_writes_keep_only_proved_shared_results(
    workers: tuple[Worker, Worker],
    posts: Collection[BsonDict],
    write: Callable[[Collection[BsonDict]], object],
    retained: AbstractSet[Read],
) -> None:
    _shared(workers, posts)
    write(posts)
    _barrier(workers[1], posts)
    for read in _READS:
        operation = workers[1].hit if read in retained else workers[1].miss
        assert operation(read) == _truth(posts, read)


@pytest.mark.parametrize(
    ("author", "published"),
    [(_OTHER_AUTHOR, True), (_AUTHOR, False)],
    ids=("excused", "unexcused"),
)
def test_writes_crossing_an_admission_reject_only_unproved_results(
    workers: tuple[Worker, Worker],
    posts: Collection[BsonDict],
    author: int,
    published: bool,
) -> None:
    admitting, serving = workers
    admitting.miss("open")
    posts.insert_one({"author_id": author})
    _barrier(serving, posts)
    admitting.run("finish")
    operation = serving.hit if published else serving.miss
    assert operation("feed") == _truth(posts, "feed")


def test_a_cursor_closed_early_publishes_nothing(
    workers: tuple[Worker, Worker], posts: Collection[BsonDict]
) -> None:
    admitting, serving = workers
    admitting.miss("open")
    admitting.run("close")
    assert serving.miss("feed") == _truth(posts, "feed")
    assert admitting.hit("feed") == _truth(posts, "feed")


def test_owner_restart_discards_and_reapplies_policies(
    server: SharedCacheServer,
    workers: tuple[Worker, Worker],
    posts: Collection[BsonDict],
) -> None:
    _shared(workers, posts)
    server.restart()
    admitting, serving = workers
    for worker in workers:
        worker.run("ready")
    for read in _READS:
        assert serving.miss(read) == _truth(posts, read)

        def shared(read: Read = read) -> bool:
            admitting.run(read)
            value, reads = serving.run(read)
            return reads == 0 and value == _truth(posts, read)

        wait_until(shared)
    posts.insert_one({"author_id": _OTHER_AUTHOR})
    _barrier(workers[1], posts)
    for read in _PARTITIONED:
        assert workers[1].hit(read) == _truth(posts, read)
