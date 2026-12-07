from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import time
from contextlib import contextmanager
from typing import TYPE_CHECKING

from pymongo import AsyncMongoClient, MongoClient
from pymongo.monitoring import CommandListener

import client_query_cache
from client_query_cache._core.stream_events import route_change_event
from client_query_cache._types import BsonDict, NonNegativeFloat, NonNegativeInt
from client_query_cache.asynchronous.manager import CacheManager as AsyncCacheManager
from client_query_cache.synchronous.manager import CacheManager
from development.benchmarks.stream_cost.errors import BenchmarkSetupError
from development.benchmarks.stream_cost.generators import (
    MEDIUM_DOCUMENT_PROFILE,
    SMALL_DOCUMENT_PROFILE,
    DocumentSizeProfile,
    generate_seeded_documents,
)

if TYPE_CHECKING:
    from collections.abc import Generator

    from pymongo.monitoring import (
        CommandFailedEvent,
        CommandStartedEvent,
        CommandSucceededEvent,
    )

    from client_query_cache import CacheConfig
    from client_query_cache._core.snapshots import CacheSnapshot
    from client_query_cache.synchronous.collection import CachedCollection

PROFILES: tuple[DocumentSizeProfile, ...] = (
    SMALL_DOCUMENT_PROFILE,
    MEDIUM_DOCUMENT_PROFILE,
)
CASE_NAMES = (
    "sync_hit",
    "async_hit",
    "sync_hit_telemetry",
    "async_hit_telemetry",
    "find_admission",
    "invalidation",
)
DOCUMENT_COUNT = 64
_HIT_OPERATIONS = 2048
_ADMISSION_OPERATIONS = 48
_INVALIDATION_ENTRIES = 24
_INVALIDATION_REPEATS = 256


def _checked(*, condition: bool, reason: str) -> None:
    if not condition:
        raise BenchmarkSetupError(reason)


def _delta(before: CacheSnapshot, after: CacheSnapshot, field: str) -> NonNegativeInt:
    return int(getattr(after, field)) - int(getattr(before, field))


class _ReadCommands(CommandListener):
    def __init__(self) -> None:
        self.finds: NonNegativeInt = 0

    def started(self, event: CommandStartedEvent) -> None:
        if event.command_name == "find" and event.database_name == "guard":
            self.finds += 1

    def succeeded(self, event: CommandSucceededEvent) -> None:
        pass

    def failed(self, event: CommandFailedEvent) -> None:
        pass


_CONFIG_TYPE: type[CacheConfig] = (
    getattr(client_query_cache, "CacheConfig", None)
    or vars(client_query_cache)["CacheCoreConfig"]
)


def _cache_config(*, enable_telemetry: bool = True) -> CacheConfig:
    if enable_telemetry and hasattr(_CONFIG_TYPE, "enable_telemetry"):
        return _CONFIG_TYPE(enable_telemetry=True)
    return _CONFIG_TYPE()


@contextmanager
def _seeded_collection(
    uri: str, profile: DocumentSizeProfile, commands: _ReadCommands | None
) -> Generator[tuple[MongoClient[BsonDict], list[BsonDict]]]:
    documents = generate_seeded_documents(profile, count=DOCUMENT_COUNT, seed=90210)
    listeners = () if commands is None else (commands,)
    with MongoClient[BsonDict](uri, event_listeners=listeners) as client:
        client["guard"]["documents"].drop()
        client["guard"]["documents"].insert_many(documents)
        try:
            yield client, documents
        finally:
            client.drop_database("guard")


def _sync_hit(
    client: MongoClient[BsonDict],
    documents: list[BsonDict],
    commands: _ReadCommands,
    *,
    enable_telemetry: bool,
) -> NonNegativeFloat:
    with CacheManager(
        client, cache_config=_cache_config(enable_telemetry=enable_telemetry)
    ) as manager:
        cached = manager["guard"]["documents"]
        expected = documents[0]
        query = {"_id": expected["_id"]}
        _checked(
            condition=cached.find_one(query) == expected,
            reason="sync hit priming returned wrong data",
        )
        before = commands.finds  # pytriage: TR5 - Capture before reads.
        started = time.perf_counter()
        actual = [cached.find_one(query) for _ in range(_HIT_OPERATIONS)]
        elapsed = time.perf_counter() - started
        _checked(
            condition=all(value == expected for value in actual),
            reason="sync hit returned wrong data",
        )
        _checked(
            condition=commands.finds == before,
            reason="sync hit was bypassed",
        )
        return elapsed


async def _async_hit(
    uri: str,
    documents: list[BsonDict],
    commands: _ReadCommands,
    *,
    enable_telemetry: bool,
) -> NonNegativeFloat:
    async with (
        AsyncMongoClient[BsonDict](uri, event_listeners=(commands,)) as client,
        AsyncCacheManager(
            client, cache_config=_cache_config(enable_telemetry=enable_telemetry)
        ) as manager,
    ):
        cached = manager["guard"]["documents"]
        expected = documents[0]
        query = {"_id": expected["_id"]}
        _checked(
            condition=await cached.find_one(query) == expected,
            reason="async hit priming returned wrong data",
        )
        before = commands.finds
        started = time.perf_counter()
        actual = [await cached.find_one(query) for _ in range(_HIT_OPERATIONS)]
        elapsed = time.perf_counter() - started
        _checked(
            condition=all(value == expected for value in actual),
            reason="async hit returned wrong data",
        )
        _checked(
            condition=commands.finds == before,
            reason="async hit was bypassed",
        )
        return elapsed


def _verify_find_admission(
    before: CacheSnapshot,
    after: CacheSnapshot,
    read_results: list[list[BsonDict]],
    documents: list[BsonDict],
) -> None:
    for index, result in enumerate(read_results):
        _checked(
            condition=result == documents[index : index + 4],
            reason="find admission returned wrong data",
        )
    _checked(
        condition=_delta(before, after, "misses") == _ADMISSION_OPERATIONS,
        reason="find admission was missing",
    )
    _checked(
        condition=_delta(before, after, "bypasses") == 0,
        reason="find admission was bypassed",
    )
    _checked(
        condition=after.entry_count >= _ADMISSION_OPERATIONS,
        reason="find result was not retained",
    )


def _find_admission(
    client: MongoClient[BsonDict], documents: list[BsonDict]
) -> NonNegativeFloat:
    with CacheManager(client, cache_config=_cache_config()) as manager:
        cached = manager["guard"]["documents"]
        before = manager.cache_core.snapshot()
        started = time.perf_counter()
        read_results = [
            list(cached.find({"index": {"$gte": index}}, sort=[("index", 1)], limit=4))
            for index in range(_ADMISSION_OPERATIONS)
        ]
        elapsed = time.perf_counter() - started
        _verify_find_admission(
            before, manager.cache_core.snapshot(), read_results, documents
        )
        return elapsed


def _verify_refresh_after_invalidation(
    manager: CacheManager[BsonDict],
    cached: CachedCollection[BsonDict],
    documents: list[BsonDict],
    ids: list[object],
) -> None:
    before_refresh = manager.cache_core.snapshot()
    for document, document_id in zip(
        documents[:_INVALIDATION_ENTRIES], ids, strict=True
    ):
        _checked(
            condition=cached.find_one({"_id": document_id}) == document,
            reason="post-invalidation read returned wrong data",
        )
    after_refresh = manager.cache_core.snapshot()
    _checked(
        condition=_delta(before_refresh, after_refresh, "misses")
        == _INVALIDATION_ENTRIES,
        reason="some targeted entries survived invalidation",
    )
    _checked(
        condition=_delta(before_refresh, after_refresh, "hits") == 0,
        reason="some targeted entries survived invalidation",
    )


def _invalidation(
    client: MongoClient[BsonDict], documents: list[BsonDict]
) -> NonNegativeFloat:
    with CacheManager(client, cache_config=_cache_config()) as manager:
        cached = manager["guard"]["documents"]
        ids = [document["_id"] for document in documents[:_INVALIDATION_ENTRIES]]
        for document, document_id in zip(
            documents[:_INVALIDATION_ENTRIES], ids, strict=True
        ):
            _checked(
                condition=cached.find_one({"_id": document_id}) == document,
                reason="invalidation priming returned wrong data",
            )
        before = manager.cache_core.snapshot()
        _checked(
            condition=before.entry_count >= _INVALIDATION_ENTRIES,
            reason="invalidation entries were not populated",
        )
        events = [
            {
                "operationType": "update",
                "ns": {"db": "guard", "coll": "documents"},
                "documentKey": {"_id": document_id},
                "wallTime": dt.datetime.now(dt.UTC),
            }
            for document_id in ids
            for _ in range(_INVALIDATION_REPEATS)
        ]
        stream_before = manager.cache_core.stream_cost_snapshot("guard")
        started = time.perf_counter()
        for event in events:
            route_change_event(manager.cache_core, "guard", event)
        elapsed = time.perf_counter() - started
        stream_after = manager.cache_core.stream_cost_snapshot("guard")
        _checked(
            condition=stream_after.invalidations - stream_before.invalidations
            == len(events),
            reason="change events did not invalidate",
        )
        _verify_refresh_after_invalidation(manager, cached, documents, ids)
        return elapsed


def run_case(uri: str, case: str, profile_name: str) -> NonNegativeFloat:
    profile = next((item for item in PROFILES if item.name == profile_name), None)
    if profile is None or case not in CASE_NAMES:
        raise ValueError("unknown guard case or document profile")
    commands = _ReadCommands() if "hit" in case else None
    with _seeded_collection(uri, profile, commands) as (client, documents):
        if case in {"async_hit", "async_hit_telemetry"}:
            assert commands is not None
            return asyncio.run(
                _async_hit(
                    uri,
                    documents,
                    commands,
                    enable_telemetry=case.endswith("_telemetry"),
                )
            )
        if case in {"sync_hit", "sync_hit_telemetry"}:
            assert commands is not None
            return _sync_hit(
                client,
                documents,
                commands,
                enable_telemetry=case.endswith("_telemetry"),
            )
        cases = {
            "find_admission": _find_admission,
            "invalidation": _invalidation,
        }
        return cases[case](client, documents)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run one bounded guard case")
    parser.add_argument("--uri", required=True)
    parser.add_argument("--case", required=True, choices=CASE_NAMES)
    parser.add_argument(
        "--profile", required=True, choices=[profile.name for profile in PROFILES]
    )
    arguments = parser.parse_args()
    elapsed_seconds = run_case(arguments.uri, arguments.case, arguments.profile)
    print(json.dumps({"elapsed_seconds": elapsed_seconds}))


if __name__ == "__main__":
    main()
