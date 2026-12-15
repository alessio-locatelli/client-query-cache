from __future__ import annotations

import asyncio
import time
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

import pymongo
import pytest
from pymongo import AsyncMongoClient, MongoClient
from pymongo.monitoring import CommandListener
from pymongo.write_concern import WriteConcern

from client_query_cache._core.stream_options import (
    DEFAULT_MAX_AWAIT_TIME_MS,
    poll_deadline_seconds,
)
from client_query_cache._types import BsonDict
from client_query_cache.asynchronous import CachedCollection as AsyncCachedCollection
from client_query_cache.asynchronous import CacheManager as AsyncCacheManager
from client_query_cache.synchronous import CachedCollection, CacheManager
from development.benchmarks.stream_cost.shared_cache.owner import (
    ChangeStreamFaultProxy,
    proxy_config_for,
)
from tests.cursor_helpers import resolved
from tests.polling import wait_until_async

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Awaitable, Callable, Mapping

    from faker import Faker
    from pymongo.collection import Collection
    from pymongo.monitoring import (
        CommandFailedEvent,
        CommandStartedEvent,
        CommandSucceededEvent,
    )

    from client_query_cache._types import (
        MaxAwaitTimeMs,
        NonNegativeFloat,
        NonNegativeInt,
    )
    from tests.conftest import CollectionName, DatabaseName, MongoDbUri

pytestmark = pytest.mark.integration

type View = CachedCollection[BsonDict] | AsyncCachedCollection[BsonDict]
type ClientTimeout = Literal["timeoutMS", "socketTimeoutMS"]

_IDLE_AWAIT_MS = 2_500
_CLIENT_TIMEOUT_MS = 500
_SLACK_SECONDS = 0.5
_ACTIVATION_TIMEOUT_SECONDS = 1.0


@dataclass
class _Commands(CommandListener):
    started_commands: list[tuple[NonNegativeFloat, Mapping[str, Any]]] = field(
        default_factory=list
    )

    def started(self, event: CommandStartedEvent) -> None:
        self.started_commands.append((time.monotonic(), event.command))

    def succeeded(self, event: CommandSucceededEvent) -> None:
        pass

    def failed(self, event: CommandFailedEvent) -> None:
        pass

    def finds(self) -> list[Mapping[str, Any]]:
        return [command for _, command in self.started_commands if "find" in command]

    def stream_opens(self) -> NonNegativeInt:
        return sum(
            "aggregate" in command and "$changeStream" in command["pipeline"][0]
            for _, command in self.started_commands
        )

    def stream_polls(self) -> list[NonNegativeFloat]:
        return [
            started
            for started, command in self.started_commands
            if "getMore" in command and command["collection"] == "$cmd.aggregate"
        ]


@dataclass(frozen=True, slots=True)
class _Cache:
    view: View
    commands: _Commands
    writer: Collection[BsonDict]
    proxy: ChangeStreamFaultProxy | None
    document_id: str

    async def read(self) -> tuple[NonNegativeInt, bool]:
        finds = len(self.commands.finds())
        document = await resolved(self.view.find_one({"_id": self.document_id}))
        assert document is not None
        revision = document["revision"]
        assert isinstance(revision, int)
        return revision, len(self.commands.finds()) == finds

    async def serves(self, revision: NonNegativeInt, *, hit: bool) -> bool:
        return await self.read() == (revision, hit)


type OpenCache = Callable[..., Awaitable[_Cache]]


@pytest.fixture(params=("sync", "async"))
async def open_cache(
    request: pytest.FixtureRequest,
    mongodb_uri: MongoDbUri,
    cached_database_name: DatabaseName,
    nonpersistent_collection_name: CollectionName,
    faker: Faker,
) -> AsyncIterator[OpenCache]:
    document_id = faker.uuid4()
    async with AsyncExitStack() as stack:
        writer_client = stack.enter_context(MongoClient[BsonDict](mongodb_uri))
        writer = writer_client[cached_database_name].get_collection(
            nonpersistent_collection_name, write_concern=WriteConcern("majority")
        )
        writer.insert_one({"_id": document_id, "revision": 0})
        stack.callback(writer_client.drop_database, cached_database_name)

        async def _open(
            *,
            max_await_time_ms: MaxAwaitTimeMs = DEFAULT_MAX_AWAIT_TIME_MS,
            client_timeout: ClientTimeout | None = None,
            stream_faults: bool = False,
        ) -> _Cache:
            uri: str = mongodb_uri
            proxy = None
            if stream_faults:
                proxy = stack.enter_context(
                    ChangeStreamFaultProxy(proxy_config_for(mongodb_uri))
                )
                stack.callback(proxy.resume)
                uri = f"mongodb://127.0.0.1:{proxy.local_port}/?directConnection=true"
            if client_timeout is not None:
                uri += f"&{client_timeout}={_CLIENT_TIMEOUT_MS}"
            commands = _Commands()
            if request.param == "sync":
                client = stack.enter_context(
                    MongoClient[BsonDict](uri, event_listeners=[commands])
                )
                manager = stack.enter_context(
                    CacheManager(client, max_await_time_ms=max_await_time_ms)
                )
                view: View = manager[cached_database_name][
                    nonpersistent_collection_name
                ]
            else:
                async_client = await stack.enter_async_context(
                    AsyncMongoClient[BsonDict](uri, event_listeners=[commands])
                )
                async_manager = await stack.enter_async_context(
                    AsyncCacheManager(async_client, max_await_time_ms=max_await_time_ms)
                )
                view = async_manager[cached_database_name][
                    nonpersistent_collection_name
                ]
            return _Cache(view, commands, writer, proxy, document_id)

        yield _open


@pytest.mark.parametrize(
    ("client_timeout", "find_bounded"),
    [("timeoutMS", True), ("socketTimeoutMS", False)],
)
async def test_an_idle_stream_outlives_its_poll_deadline_and_the_activating_timeout(
    open_cache: OpenCache, client_timeout: ClientTimeout, *, find_bounded: bool
) -> None:
    cache = await open_cache(
        max_await_time_ms=_IDLE_AWAIT_MS, client_timeout=client_timeout
    )
    with pymongo.timeout(_ACTIVATION_TIMEOUT_SECONDS):
        await cache.read()
    await wait_until_async(lambda: cache.serves(0, hit=True))
    finds = len(cache.commands.finds())

    await asyncio.sleep(poll_deadline_seconds(_IDLE_AWAIT_MS) + _SLACK_SECONDS)
    served = await cache.read()
    await resolved(cache.view.raw.find_one({"_id": cache.document_id}))

    assert served == (0, True)
    assert cache.commands.stream_opens() == 1
    [application_find] = cache.commands.finds()[finds:]
    assert [
        maximum <= _CLIENT_TIMEOUT_MS
        for key, maximum in application_find.items()
        if key == "maxTimeMS"
    ] == ([True] if find_bounded else [])


async def test_a_stalled_stream_stops_hits_and_reopens_without_stale_entries(
    open_cache: OpenCache,
) -> None:
    cache = await open_cache(stream_faults=True)
    assert cache.proxy is not None
    await wait_until_async(lambda: cache.serves(0, hit=True))
    paused = time.monotonic()
    cache.proxy.pause_change_streams()
    await wait_until_async(lambda: cache.commands.stream_polls()[-1] > paused)
    held = cache.commands.stream_polls()[-1]
    cache.writer.update_one({"_id": cache.document_id}, {"$set": {"revision": 1}})

    await wait_until_async(lambda: cache.serves(1, hit=False))
    stopped = time.monotonic()
    current = await cache.read()
    cache.proxy.resume()
    await wait_until_async(lambda: cache.serves(1, hit=True))

    assert stopped - held <= (
        poll_deadline_seconds(DEFAULT_MAX_AWAIT_TIME_MS) + _SLACK_SECONDS
    )
    assert current == (1, False)
