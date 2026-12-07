from __future__ import annotations

import statistics
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, TypedDict

from pymongo import MongoClient, ReadPreference
from pymongo.monitoring import CommandListener

from client_query_cache._types import (
    BsonDict,
    NonNegativeFloat,
    NonNegativeInt,
    PositiveFloat,
)
from client_query_cache.synchronous._manager import CacheManager

if TYPE_CHECKING:
    from collections.abc import Sequence
    from multiprocessing import Queue
    from multiprocessing.synchronize import Event as EventClass

    from pymongo.monitoring import (
        CommandFailedEvent,
        CommandStartedEvent,
        CommandSucceededEvent,
    )

DATABASE_NAME = "real_server_benchmark"
COLLECTION_NAME = "documents"

_FIND_COMMAND_NAME = "find"
_CONNECT_TIMEOUT_MS = 5_000
_SERVER_SELECTION_TIMEOUT_MS = 5_000
_SOCKET_TIMEOUT_MS = 5_000


@dataclass(frozen=True, slots=True)
class ReadPhaseResult:
    duration_seconds: NonNegativeFloat
    median_read_seconds: NonNegativeFloat
    find_command_count: NonNegativeInt
    max_observed_counter: int  # -1 when no counter was observed.


def _bounded_mongo_client(
    uri: str, *, event_listeners: Sequence[CommandListener] = ()
) -> MongoClient[BsonDict]:
    return MongoClient[BsonDict](
        uri,
        connectTimeoutMS=_CONNECT_TIMEOUT_MS,
        serverSelectionTimeoutMS=_SERVER_SELECTION_TIMEOUT_MS,
        socketTimeoutMS=_SOCKET_TIMEOUT_MS,
        event_listeners=event_listeners,
    )


def drop_benchmark_collection(uri: str, collection_name: str) -> None:
    with _bounded_mongo_client(uri) as client:
        client[DATABASE_NAME][collection_name].drop()


def preflight_ping(uri: str) -> None:
    with _bounded_mongo_client(uri) as client:
        client.admin.command("hello", read_preference=ReadPreference.PRIMARY)


def run_preflight_and_start_clock(uri: str) -> NonNegativeFloat:
    preflight_ping(uri)
    return time.perf_counter()


class _FindCommandCounter(CommandListener):
    def __init__(self) -> None:
        self.find_command_count = 0

    def started(self, event: CommandStartedEvent) -> None:
        if event.command_name == _FIND_COMMAND_NAME:
            self.find_command_count += 1

    def succeeded(self, event: CommandSucceededEvent) -> None:
        pass

    def failed(self, event: CommandFailedEvent) -> None:
        pass


def write_documents_until_stopped(
    uri: str,
    seed_documents: Sequence[BsonDict],
    document_ids: Sequence[str],
    *,
    update_interval_seconds: PositiveFloat,
    stop_event: EventClass,
    collection_name: str,
    ready_event: EventClass,
) -> None:
    drop_benchmark_collection(uri, collection_name)
    with _bounded_mongo_client(uri) as client:
        collection = client[DATABASE_NAME][collection_name]
        collection.insert_many(seed_documents)
        ready_event.set()
        update_index = 0
        while not stop_event.is_set():
            document_id = document_ids[update_index % len(document_ids)]
            collection.update_one(
                {"_id": document_id}, {"$set": {"counter": update_index}}
            )
            update_index += 1
            stop_event.wait(update_interval_seconds)


def _read_each_document(
    collection: Any,  # noqa: ANN401 - Share this workload across raw and cached collections.
    document_ids: Sequence[str],
    read_seconds: list[NonNegativeFloat],
) -> int:
    max_counter = -1
    for document_id in document_ids:
        read_start = time.perf_counter()
        document = collection.find_one({"_id": document_id})
        read_seconds.append(time.perf_counter() - read_start)
        if document is not None:
            counter = _counter_or_default(document)
            max_counter = max(max_counter, counter)
    return max_counter


class CounterDocument(TypedDict, total=False):
    counter: NonNegativeInt


def _counter_or_default(document: CounterDocument) -> int:
    try:
        counter = document["counter"]
    except KeyError:
        return -1
    return counter


def seed_document_ids(seed_documents: Sequence[BsonDict]) -> list[str]:
    document_ids: list[str] = []
    for document in seed_documents:
        document_id = document["_id"]
        assert isinstance(document_id, str)
        document_ids.append(document_id)
    return document_ids


def _timed_read_cycles(
    collection: Any,  # noqa: ANN401 - Share this workload across raw and cached collections.
    document_ids: Sequence[str],
    warmup_cycles: NonNegativeInt,
    measured_cycles: NonNegativeInt,
    counter: _FindCommandCounter,
) -> ReadPhaseResult:
    warmup_read_seconds: list[NonNegativeFloat] = []
    for _ in range(warmup_cycles):
        _read_each_document(collection, document_ids, warmup_read_seconds)
    counter.find_command_count = 0
    read_seconds: list[NonNegativeFloat] = []
    start = time.perf_counter()
    max_observed_counter = -1
    for _ in range(measured_cycles):
        max_observed_counter = max(
            max_observed_counter,
            _read_each_document(collection, document_ids, read_seconds),
        )
    duration = time.perf_counter() - start
    return ReadPhaseResult(
        duration_seconds=duration,
        median_read_seconds=statistics.median(read_seconds),
        find_command_count=counter.find_command_count,
        max_observed_counter=max_observed_counter,
    )


def read_documents_repeatedly(
    uri: str,
    document_ids: Sequence[str],
    *,
    use_cache: bool,
    warmup_cycles: NonNegativeInt,
    measured_cycles: NonNegativeInt,
    collection_name: str,
) -> ReadPhaseResult:
    counter = _FindCommandCounter()
    with _bounded_mongo_client(uri, event_listeners=[counter]) as client:
        if use_cache:
            manager = CacheManager(client)
            try:
                cached_collection = manager[DATABASE_NAME][collection_name]
                return _timed_read_cycles(
                    cached_collection,
                    document_ids,
                    warmup_cycles,
                    measured_cycles,
                    counter,
                )
            finally:
                manager.close()
        raw_collection = client[DATABASE_NAME][collection_name]
        return _timed_read_cycles(
            raw_collection, document_ids, warmup_cycles, measured_cycles, counter
        )


def read_documents_repeatedly_into_queue(
    result_queue: Queue[ReadPhaseResult],
    uri: str,
    document_ids: Sequence[str],
    *,
    use_cache: bool,
    warmup_cycles: NonNegativeInt,
    measured_cycles: NonNegativeInt,
    collection_name: str,
) -> None:
    read_result = read_documents_repeatedly(
        uri,
        document_ids,
        use_cache=use_cache,
        warmup_cycles=warmup_cycles,
        measured_cycles=measured_cycles,
        collection_name=collection_name,
    )
    result_queue.put(read_result)
