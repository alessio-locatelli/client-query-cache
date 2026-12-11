"""Measure cyclic collection during public, process-local cache reads on Linux."""

from __future__ import annotations

import argparse
import asyncio
import gc
import json
import math
import resource
import statistics
import sys
import time
from array import array
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import dataclass
from threading import Barrier, Event, Thread
from typing import TYPE_CHECKING, Any

from psutil import Process
from pymongo import AsyncMongoClient, MongoClient, ReturnDocument

from client_query_cache import CacheConfig
from client_query_cache.asynchronous import CacheManager as AsyncCacheManager
from client_query_cache.synchronous import CacheManager
from development.research.gc_hot_paths.diagnostics import QueryCommands, trace_decode

if TYPE_CHECKING:
    from collections.abc import Callable


type Document = dict[str, Any]

_DATABASE = "cqc_gc_hot_paths"
_KEYS = 4096
_LARGE = 1024
_CHURN = 512
_CAPACITY = 128
_CONCURRENCY = 4
_BATCH = 32
# A stride coprime to the batch size samples every position, including after a yield.
_WARM_STRIDE = 17
_SAMPLE_CAPACITY = 262_144


def seed(uri: str) -> None:
    # Seed only a fresh, disposable replica set. All measured runs reuse this data.
    with MongoClient[Document](uri) as client:
        db = client[_DATABASE]
        db.small.insert_many(
            {"_id": i, "name": f"item-{i}", "price": 799, "body": "x" * 140}
            for i in range(_KEYS)
        )
        db.large.insert_many(
            {
                "_id": i,
                "body": "x" * 500,
                "tags": ["outdoor", "seasonal"],
                "offers": [{"seller": j, "price": 799 + j} for j in range(4)],
            }
            for i in range(_LARGE)
        )
        db.state.insert_one({"_id": 0, "revision": 0})


class Collections:
    __slots__ = ("cpu_ns", "start_cpu", "start_wall", "wall_ns")

    def __init__(self) -> None:
        self.wall_ns = [0, 0, 0]
        self.cpu_ns = [0, 0, 0]
        self.start_wall = 0
        self.start_cpu = 0

    def tick(self, phase: str, info: dict[str, int]) -> None:
        if phase == "start":
            self.start_wall = time.perf_counter_ns()
            self.start_cpu = time.thread_time_ns()
        else:
            generation = info["generation"]
            self.cpu_ns[generation] += time.thread_time_ns() - self.start_cpu
            self.wall_ns[generation] += time.perf_counter_ns() - self.start_wall


class Samples:
    __slots__ = ("count", "stride", "values")

    def __init__(self, stride: int) -> None:
        self.stride = stride
        self.values = array("Q", [0]) * (_SAMPLE_CAPACITY if stride else 0)
        self.count = 0

    def add(self, elapsed_ns: int) -> None:
        if self.count == len(self.values):
            raise RuntimeError("latency buffer filled; increase the sampling stride")
        self.values[self.count] = elapsed_ns
        self.count += 1


@dataclass(slots=True)
class Window:
    seconds: float
    ends: float = 0.0

    def start(self) -> None:
        self.ends = time.perf_counter() + self.seconds


def measure(
    window: Window,
    activity: Callable[[], int],
    samples: list[Samples],
    *,
    observe: bool,
    commands: QueryCommands | None,
) -> dict[str, Any]:
    process = Process()

    def rss_kib() -> int:
        return process.memory_info().rss // 1024

    memory = [rss_kib()]
    stopped = Event()

    def sample_memory() -> None:
        while not stopped.wait(0.5):
            memory.append(rss_kib())

    sampler = Thread(target=sample_memory)
    sampler.start()
    meter = Collections()
    before = gc.get_stats()
    if observe:
        gc.callbacks.append(meter.tick)
    # Bracket the activity with driver command snapshots.
    before_commands = commands.snapshot() if commands else None  # pytriage: TR11
    wall = time.perf_counter()
    cpu = time.process_time()
    try:
        operations = activity()
        cpu = time.process_time() - cpu
        wall = time.perf_counter() - wall
    finally:
        if observe:
            gc.callbacks.remove(meter.tick)
        stopped.set()
        sampler.join()
    if commands is not None and before_commands is not None:
        query_commands = commands.snapshot() - before_commands
        if query_commands:
            message = f"warm window sent query commands: {dict(query_commands)}"
            raise RuntimeError(message)
    after = gc.get_stats()
    before_collect = rss_kib()
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    start = time.perf_counter()
    deferred = gc.collect()  # pytriage: TR5 (time the same call that returns the count)
    deferred_seconds = time.perf_counter() - start
    after_collect = rss_kib()
    values = sorted(ns / 1e9 for batch in samples for ns in batch.values[: batch.count])
    latency = {
        name: values[math.ceil(fraction * len(values)) - 1]
        for name, fraction in (
            ("p50", 0.5),
            ("p95", 0.95),
            ("p99", 0.99),
            ("p999", 0.999),
        )
        if values
    }
    return {
        "seconds": wall,
        "workload_seconds": window.seconds,
        "cpu_seconds": cpu,
        "operations": operations,
        "operations_per_second": operations / wall,
        "query_commands": 0 if commands is not None else None,
        "latency_seconds": latency,
        "latency_samples": len(values),
        "rss_start_kib": memory[0],
        "rss_steady_kib": statistics.median(memory[len(memory) // 2 :]),
        "rss_peak_kib": max(*memory, before_collect),
        "rss_process_high_water_kib": peak,
        "rss_before_collect_kib": before_collect,
        "rss_after_collect_kib": after_collect,
        "collections": [
            post["collections"] - pre["collections"]
            for pre, post in zip(before, after, strict=True)
        ],
        "collected": [
            post["collected"] - pre["collected"]
            for pre, post in zip(before, after, strict=True)
        ],
        "gc_wall_ns": meter.wall_ns if observe else None,
        "gc_cpu_ns": meter.cpu_ns if observe else None,
        "deferred_seconds": deferred_seconds,
        "deferred_objects": deferred,
    }


def sync_workload(args: argparse.Namespace) -> dict[str, Any]:
    churn = args.case == "churn"
    large = args.case == "large"
    workers = _CONCURRENCY if args.case == "threads" else 1
    config = CacheConfig(
        max_entries=_CAPACITY if churn else None, enable_telemetry=args.validate
    )
    commands = None if churn else QueryCommands(_DATABASE)
    with (
        MongoClient[Document](
            args.uri, event_listeners=() if commands is None else (commands,)
        ) as client,
        CacheManager(client, cache_config=config) as manager,
        ThreadPoolExecutor(max_workers=workers) as pool,
    ):
        database = client[_DATABASE]
        view = manager.get_cached_collection(
            database.large if large else database.small
        )
        state = manager.get_cached_collection(database.state)
        keys = tuple({"_id": i} for i in range(_CHURN if churn else _KEYS))
        state_key = {"_id": 0}

        def read_one(index: int) -> Document | None:
            return view.find_one(keys[index % len(keys)])

        def read_large(_index: int) -> list[Document]:
            return view.find({}).to_list()

        read = read_large if large else read_one
        warmup = 1 if large else _CAPACITY if churn else len(keys)
        for index in range(warmup):
            warmed_value = read(index)
            if not warmed_value or (large and len(warmed_value) != _LARGE):
                raise RuntimeError("seed data is missing")
            del warmed_value
        if churn:
            state.find_one(state_key)
        writes = 0

        def invalidate() -> None:
            nonlocal writes
            expected = database.state.find_one_and_update(
                state_key,
                {"$inc": {"revision": 1}},
                return_document=ReturnDocument.AFTER,
            )
            deadline = time.perf_counter() + 5
            while state.find_one(state_key) != expected:
                if time.perf_counter() > deadline:
                    raise RuntimeError(
                        "change stream did not invalidate the cached value"
                    )
                time.sleep(0.0001)
            writes += 1

        def run(window: Window, samples: list[Samples]) -> int:
            ready = Barrier(workers, action=window.start)

            def worker(worker_id: int) -> int:
                sample = samples[worker_id]
                count = 0
                ready.wait(10)
                while time.perf_counter() < window.ends:
                    if churn:
                        invalidate()
                    for _ in range(_BATCH):
                        index = worker_id + count * workers
                        if sample.stride and count % sample.stride == 0:
                            start = time.perf_counter_ns()
                            read(index)
                            sample.add(time.perf_counter_ns() - start)
                        else:
                            read(index)
                        count += 1
                return count

            return sum(pool.map(worker, range(workers))) if workers > 1 else worker(0)

        run(Window(0.5), [Samples(0) for _ in range(workers)])
        before = manager.snapshot() if args.validate else None
        writes = 0
        before_invalidations = (
            manager.stream_cost_snapshot(_DATABASE).invalidations
            if args.validate
            else 0
        )
        window = Window(args.seconds)
        samples = [
            Samples(0 if args.unobserved else 1 if large or churn else _WARM_STRIDE)
            for _ in range(workers)
        ]
        diagnostic = (
            trace_decode(manager._cache)  # noqa: SLF001 - Inspect only this disposable cache.
            if args.attribute_decode
            else nullcontext()
        )
        with diagnostic as attribution:
            record = measure(
                window,
                lambda: run(window, samples),
                samples,
                observe=not args.unobserved,
                commands=commands,
            )
        if attribution is not None:
            record["decode_attribution"] = attribution
        after = manager.snapshot() if args.validate else None
        record["writes"] = writes
        if before is not None and after is not None:
            hits = after.hits - before.hits
            misses = after.misses - before.misses
            evictions = after.evictions - before.evictions
            invalidations = (
                manager.stream_cost_snapshot(_DATABASE).invalidations
                - before_invalidations
            )
            if churn:
                if not (
                    misses >= record["operations"]
                    and evictions > 0
                    and invalidations >= record["writes"] > 0
                    and after.entry_count == _CAPACITY
                ):
                    message = (
                        f"churn was not exercised: {misses=}, {evictions=}, "
                        f"{invalidations=}, {after=}"
                    )
                    raise RuntimeError(message)
            elif hits != record["operations"]:
                message = (
                    f"expected all warm hits, got {hits} of {record['operations']}"
                )
                raise RuntimeError(message)
            record["validation"] = {
                "hits": hits,
                "misses": misses,
                "evictions": evictions,
                "invalidations": invalidations,
            }
        return record


async def async_workload(args: argparse.Namespace) -> dict[str, Any]:
    config = CacheConfig(enable_telemetry=args.validate)
    commands = QueryCommands(_DATABASE)
    async with (
        AsyncMongoClient[Document](args.uri, event_listeners=(commands,)) as client,
        AsyncCacheManager(client, cache_config=config) as manager,
    ):
        view = manager.get_cached_collection(client[_DATABASE].small)
        keys = tuple({"_id": i} for i in range(_KEYS))
        for key in keys:
            if await view.find_one(key) is None:
                raise RuntimeError("seed data is missing")

        async def run(window: Window, samples: list[Samples]) -> int:
            window.start()

            async def worker(worker_id: int) -> int:
                sample = samples[worker_id]
                count = 0
                while time.perf_counter() < window.ends:
                    for _ in range(_BATCH):
                        key = keys[(worker_id + count * _CONCURRENCY) % len(keys)]
                        if sample.stride and count % sample.stride == 0:
                            start = time.perf_counter_ns()
                            await view.find_one(key)
                            sample.add(time.perf_counter_ns() - start)
                        else:
                            await view.find_one(key)
                        count += 1
                    # Hot reads can complete without yielding. Let peer tasks and
                    # the change stream run between batches.
                    await asyncio.sleep(0)
                return count

            return sum(await asyncio.gather(*(worker(i) for i in range(_CONCURRENCY))))

        await run(Window(0.5), [Samples(0) for _ in range(_CONCURRENCY)])
        before = manager.snapshot() if args.validate else None
        window = Window(args.seconds)
        samples = [
            Samples(0 if args.unobserved else _WARM_STRIDE) for _ in range(_CONCURRENCY)
        ]
        # Keep the async client and reads on one event loop. The recorder drives the
        # measurement from a thread while the loop runs the workload coroutine.
        loop = asyncio.get_running_loop()

        def activity() -> int:
            return asyncio.run_coroutine_threadsafe(run(window, samples), loop).result()

        record = await asyncio.to_thread(
            measure,
            window,
            activity,
            samples,
            observe=not args.unobserved,
            commands=commands,
        )
        if before is not None:
            hits = manager.snapshot().hits - before.hits
            if hits != record["operations"]:
                message = (
                    f"expected all warm hits, got {hits} of {record['operations']}"
                )
                raise RuntimeError(message)
            record["validation"] = {"hits": hits}
        return record


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uri", required=True)
    parser.add_argument(
        "--case",
        choices=("small", "large", "threads", "async", "churn", "seed"),
        required=True,
    )
    parser.add_argument("--gc", choices=("default", "disabled"), default="default")
    parser.add_argument("--seconds", type=float, default=12)
    parser.add_argument(
        "--validate", action="store_true", help="Verify cache activity with telemetry."
    )
    parser.add_argument(
        "--unobserved",
        action="store_true",
        help="Skip per-read latency samples and GC timing callbacks.",
    )
    parser.add_argument(
        "--attribute-decode",
        action="store_true",
        help="Trace BSON decoding and core referents for small and large hits.",
    )
    args = parser.parse_args()
    if args.case == "seed":
        seed(args.uri)
        return
    if not math.isfinite(args.seconds) or args.seconds <= 0:
        parser.error("--seconds must be positive and finite")
    if args.attribute_decode and args.case not in {"small", "large"}:
        parser.error("--attribute-decode requires the small or large case")
    if args.gc == "disabled":
        gc.disable()
    else:
        gc.enable()
    record = (
        asyncio.run(async_workload(args))
        if args.case == "async"
        else sync_workload(args)
    )
    print(
        json.dumps(
            {
                "case": args.case,
                "gc": args.gc,
                "threshold": gc.get_threshold(),
                "python": sys.version.split()[0],
                **record,
            }
        )
    )


if __name__ == "__main__":
    main()
