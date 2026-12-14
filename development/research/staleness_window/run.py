from __future__ import annotations

import argparse
import json
import math
import multiprocessing
import os
import platform
import sys
import threading
import time
from array import array
from contextlib import ExitStack
from ctypes import c_longlong
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Literal
from uuid import uuid4

import pymongo
from pymongo import MongoClient, monitoring
from pymongo.write_concern import WriteConcern

from client_query_cache import CacheManager, SharedCacheManager, SharedCacheServer
from client_query_cache._types import (
    BsonDict,
    NonNegativeFloat,
    NonNegativeInt,
    PositiveFloat,
    PositiveInt,
)
from development.benchmarks.stream_cost.compression_run import _revision
from development.benchmarks.stream_cost.multiprocess_run import reclaim_workers
from development.benchmarks.stream_cost.topology import (
    IsolatedReplicaSet,
    ResourceLimits,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from multiprocessing.connection import Connection
    from multiprocessing.process import BaseProcess

    from pymongo.monitoring import (
        CommandFailedEvent,
        CommandStartedEvent,
        CommandSucceededEvent,
    )

    from client_query_cache import CachedCollection, SharedCachedCollection

DATABASE_PREFIX = "cqc_staleness_"
COLLECTION = "probe"
DOCUMENT_ID = "probe"
NOT_RESIDENT = -1
LOCAL_LIMITS = ResourceLimits(cpus=1.0, memory="1g")
WARMUP_TIMEOUT_SECONDS = 60.0
DRAIN_INTERVALS = 4
WRITE_TIMEOUT_MS = 10_000
WRITER_STARTUP_SECONDS = 60.0
MINIMUM_DRAIN_SECONDS = 1.0
SHARES_ABOVE_MS = (10, 100, 1_000)
PERCENTILES = (0.5, 0.95, 0.99)

type Outcome = Literal["stale", "fresh", "incomplete", "excluded"]


@dataclass(slots=True)
class ReadRun:
    revision: NonNegativeInt
    hit: bool
    first_start: NonNegativeFloat
    first_end: NonNegativeFloat
    last_start: NonNegativeFloat
    last_end: NonNegativeFloat
    count: PositiveInt


@dataclass(frozen=True, slots=True)
class Write:
    revision: PositiveInt
    scheduled: NonNegativeFloat
    started: NonNegativeFloat
    acknowledged: NonNegativeFloat
    resident: bool


@dataclass(frozen=True, slots=True)
class Classification:
    revision: PositiveInt
    outcome: Outcome
    window_seconds: NonNegativeFloat | None
    superseded: bool


class FindCounter(monitoring.CommandListener):
    def __init__(self) -> None:
        self.finds = 0

    def started(self, event: CommandStartedEvent) -> None:
        if event.command_name == "find":
            self.finds += 1

    def succeeded(self, event: CommandSucceededEvent) -> None:
        pass

    def failed(self, event: CommandFailedEvent) -> None:
        pass


def classify(writes: Sequence[Write], runs: Sequence[ReadRun]) -> list[Classification]:
    observed = {run.revision for run in runs}
    latest = max(observed, default=0)
    classifications = []
    for write in writes:
        superseded = write.revision not in observed and latest > write.revision
        if not write.resident:
            classifications.append(
                Classification(write.revision, "excluded", None, superseded)
            )
            continue
        after = [run for run in runs if run.last_start > write.acknowledged]
        stale = [
            index for index, run in enumerate(after) if run.revision < write.revision
        ]
        outcome: Outcome
        window = None
        if not after:
            outcome = "incomplete"
        elif not stale:
            outcome = "fresh"
        elif any(run.revision >= write.revision for run in after[stale[-1] + 1 :]):
            outcome = "stale"
            window = after[stale[-1]].last_end - write.acknowledged
        else:
            outcome = "incomplete"
        classifications.append(
            Classification(write.revision, outcome, window, superseded)
        )
    return classifications


def nearest_rank(ordered: Sequence[float], quantile: float) -> float:
    return ordered[max(math.ceil(quantile * len(ordered)) - 1, 0)]


def distribution(values: Sequence[float]) -> dict[str, float | int]:
    ordered = sorted(values)
    summary: dict[str, float | int] = {"count": len(ordered)}
    if ordered:
        for quantile in PERCENTILES:
            summary[f"p{round(quantile * 100)}"] = nearest_rank(ordered, quantile)
        summary["max"] = ordered[-1]
    return summary


def summarize(
    classifications: Sequence[Classification],
    durations: Mapping[bool, Sequence[float]],
    poll_interval: NonNegativeFloat,
) -> dict[str, object]:
    counts = {
        outcome: sum(item.outcome == outcome for item in classifications)
        for outcome in ("stale", "fresh", "incomplete", "excluded")
    }
    measured = counts["stale"] + counts["fresh"]
    windows_ms = [
        item.window_seconds * 1_000
        for item in classifications
        if item.window_seconds is not None
    ]
    hit_ms = [value * 1_000 for value in durations[True]]
    return {
        "writes": len(classifications),
        "classes": counts,
        "superseded": {
            outcome: sum(
                item.superseded and item.outcome == outcome for item in classifications
            )
            for outcome in counts
        },
        "measured_writes": measured,
        "stale_share": counts["stale"] / measured if measured else None,
        "stale_window_ms": distribution(windows_ms)
        | {
            f"share_above_{limit}_ms": (
                sum(window > limit for window in windows_ms) / len(windows_ms)
                if windows_ms
                else None
            )
            for limit in SHARES_ABOVE_MS
        },
        "hit_read_ms": distribution(hit_ms),
        "miss_read_ms": distribution([value * 1_000 for value in durations[False]]),
        "resolution_ms": poll_interval * 1_000
        + (nearest_rank(sorted(hit_ms), 0.99) if hit_ms else 0.0),
    }


class Reader:
    __slots__ = (
        "counter",
        "durations",
        "errors",
        "latest",
        "poll_interval",
        "runs",
        "stop",
        "view",
    )

    def __init__(
        self,
        view: CachedCollection[BsonDict] | SharedCachedCollection[BsonDict],
        counter: FindCounter,
        latest: c_longlong,
        poll_interval: NonNegativeFloat,
    ) -> None:
        self.view = view
        self.counter = counter
        self.latest = latest
        self.poll_interval = poll_interval
        self.stop = threading.Event()
        self.runs: list[ReadRun] = []
        self.durations = {True: array("d"), False: array("d")}
        self.errors: list[BaseException] = []

    def run(self) -> None:
        try:
            self._poll()
        except BaseException as error:
            self.errors.append(error)
            raise

    def _poll(self) -> None:
        current: ReadRun | None = None
        while not self.stop.is_set():
            finds = self.counter.finds
            start = time.monotonic()
            document = self.view.find_one({"_id": DOCUMENT_ID})
            end = time.monotonic()
            assert document is not None
            hit = self.counter.finds == finds
            revision = document["revision"]
            assert isinstance(revision, int)
            self.durations[hit].append(end - start)
            self.latest.value = revision if hit else NOT_RESIDENT
            if current is not None and (current.revision, current.hit) == (
                revision,
                hit,
            ):
                current.last_start = start
                current.last_end = end
                current.count += 1
            else:
                current = ReadRun(revision, hit, start, end, start, end, 1)
                self.runs.append(current)
            if self.poll_interval:
                time.sleep(self.poll_interval)


def write_loop(
    target: tuple[str, str],
    writes: PositiveInt,
    interval: PositiveFloat,
    latest: c_longlong,
    acknowledged: Connection,
) -> None:
    uri, database = target
    with MongoClient[BsonDict](uri, timeoutMS=WRITE_TIMEOUT_MS) as client:
        collection = client[database].get_collection(
            COLLECTION, write_concern=WriteConcern("majority")
        )
        records = []
        begin = time.monotonic() + interval
        for revision in range(1, writes + 1):
            scheduled = begin + (revision - 1) * interval
            delay = scheduled - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            resident = latest.value == revision - 1
            started = time.monotonic()
            collection.update_one(
                {"_id": DOCUMENT_ID}, {"$set": {"revision": revision}}
            )
            records.append(
                Write(revision, scheduled, started, time.monotonic(), resident)
            )
        acknowledged.send([asdict(record) for record in records])


def join_reader(thread: threading.Thread) -> None:
    thread.join(WRITE_TIMEOUT_MS / 1_000)
    if thread.is_alive():
        message = "the reader thread did not stop in time"
        raise RuntimeError(message)


def reclaim_writer(writer: BaseProcess) -> None:
    reclaim_workers((writer,), time.monotonic() + WRITER_STARTUP_SECONDS, graceful=True)


def await_warm(latest: c_longlong, reader: threading.Thread) -> None:
    deadline = time.monotonic() + WARMUP_TIMEOUT_SECONDS
    while latest.value != 0:
        if not reader.is_alive() or time.monotonic() > deadline:
            message = "the reader never observed a cache hit of the initial revision"
            raise RuntimeError(message)
        time.sleep(0.01)


def measure(uri: str, arguments: argparse.Namespace) -> dict[str, object]:
    started = datetime.now(UTC).isoformat()
    context = multiprocessing.get_context("spawn")
    latest = context.RawValue(c_longlong, NOT_RESIDENT)
    counter = FindCounter()
    database = DATABASE_PREFIX + uuid4().hex[:16]
    with ExitStack() as stack:
        setup = stack.enter_context(MongoClient[BsonDict](uri))
        collection = setup[database].get_collection(
            COLLECTION, write_concern=WriteConcern("majority")
        )
        collection.insert_one({"_id": DOCUMENT_ID, "revision": 0})
        stack.callback(collection.drop)
        server_version = setup.server_info()["version"]
        client = stack.enter_context(
            MongoClient[BsonDict](
                uri, event_listeners=[counter], timeoutMS=WRITE_TIMEOUT_MS
            )
        )
        view: CachedCollection[BsonDict] | SharedCachedCollection[BsonDict]
        if arguments.manager == "local":
            manager = stack.enter_context(CacheManager(client))
            view = manager.get_cached_collection(client[database][COLLECTION])
        else:
            server = stack.enter_context(SharedCacheServer(uri, (database,)))
            shared = stack.enter_context(SharedCacheManager(client, server.connection))
            view = shared.get_cached_collection(client[database][COLLECTION])
        reader = Reader(view, counter, latest, arguments.poll_interval)
        thread = threading.Thread(target=reader.run)
        thread.start()
        stack.callback(join_reader, thread)
        stack.callback(reader.stop.set)
        await_warm(latest, thread)
        receiver, sender = context.Pipe(duplex=False)
        writer = context.Process(
            target=write_loop,
            args=(
                (uri, database),
                arguments.writes,
                arguments.write_interval,
                latest,
                sender,
            ),
        )
        writer.start()
        stack.callback(reclaim_writer, writer)
        sender.close()
        deadline = WRITER_STARTUP_SECONDS + arguments.writes * (
            arguments.write_interval + WRITE_TIMEOUT_MS / 1_000
        )
        if not receiver.poll(deadline):
            message = "the writer process did not report its writes in time"
            raise RuntimeError(message)
        records = receiver.recv()
        writer.join(WRITER_STARTUP_SECONDS)
        time.sleep(
            max(MINIMUM_DRAIN_SECONDS, DRAIN_INTERVALS * arguments.write_interval)
        )
        reader.stop.set()
        join_reader(thread)
    if reader.errors:
        raise reader.errors[0]
    writes = [Write(**record) for record in records]
    classifications = classify(writes, reader.runs)
    return {
        "configuration": {
            "manager": arguments.manager,
            "target": arguments.target,
            "writes": arguments.writes,
            "write_interval_seconds": arguments.write_interval,
            "poll_interval_seconds": arguments.poll_interval,
        },
        "environment": {
            "started": started,
            "revision": _revision(),
            "python": sys.version,
            "pymongo": pymongo.version,
            "server_version": server_version,
            "platform": platform.platform(),
            "cpu_count": os.cpu_count(),
        },
        "summary": summarize(
            classifications, reader.durations, arguments.poll_interval
        ),
        "writes": [asdict(write) for write in writes],
        "read_runs": [asdict(run) for run in reader.runs],
        "classifications": [asdict(item) for item in classifications],
    }


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Measure how long a cached read can return the previous value "
        "after an acknowledged write"
    )
    parser.add_argument("--manager", choices=("local", "shared"), required=True)
    parser.add_argument("--target", choices=("local", "remote"), required=True)
    parser.add_argument("--writes", type=int, default=1_000)
    parser.add_argument("--write-interval", type=float, default=0.05)
    parser.add_argument("--poll-interval", type=float, default=0.0)
    parser.add_argument("--output", type=Path, required=True)
    arguments = parser.parse_args(argv)
    if arguments.target == "remote":
        report = measure(os.environ["REAL_MONGODB_URI"], arguments)
    else:
        with IsolatedReplicaSet(LOCAL_LIMITS) as replica_set:
            report = measure(replica_set.uri, arguments)
    arguments.output.parent.mkdir(parents=True, exist_ok=True)
    arguments.output.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps(report["summary"], indent=1))


if __name__ == "__main__":
    main()
