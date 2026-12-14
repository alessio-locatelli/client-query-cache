from __future__ import annotations

import argparse
import json
import multiprocessing
import statistics
import sys
import threading
import time
from array import array
from contextlib import ExitStack
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from random import Random
from typing import TYPE_CHECKING, cast

import pymongo
from pymongo import MongoClient

from client_query_cache import CacheConfig, CacheManager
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
    from collections.abc import Sequence
    from multiprocessing.connection import Connection
    from multiprocessing.process import BaseProcess
    from multiprocessing.synchronize import Event

DATABASE = "server_contention"
COLLECTION = "items"
DOCUMENTS = 1_000
LIMITS = ResourceLimits(cpus=1.0, memory="1g")
STREAMS = 4
TARGET_UTILIZATION = 0.9
MAX_CONCURRENCY = 6
READS_PER_WRITE = 60
HELD_WRITE_RATE_TOLERANCE = 0.05
CHILD_TIMEOUT_SECONDS = 30.0
WRITE_TIMEOUT_MS = 10_000
CALIBRATION_SECONDS = 10.0
WARM_SECONDS = 3.0
BLOCK_SECONDS = 30.0
IDLE_SECONDS = 60.0
BLOCKS = 5
READY_TIMEOUT_SECONDS = 60.0
DRAIN_SECONDS = 1.0
SECONDS_PER_MINUTE = 60.0


@dataclass(frozen=True, slots=True)
class Block:
    streams: NonNegativeInt
    concurrency: NonNegativeInt
    write_rate: NonNegativeFloat
    seconds: PositiveFloat
    server_cpu_seconds: NonNegativeFloat
    getmores: NonNegativeInt
    reads: NonNegativeInt
    latency_ms: dict[str, float] | None
    writes: NonNegativeInt
    writes_total: NonNegativeInt
    invalidations: list[tuple[int, str]] | None

    @property
    def server_cpu_utilization(self) -> float:
        return self.server_cpu_seconds / self.seconds / LIMITS.cpus

    @property
    def throughput(self) -> float:
        return self.reads / self.seconds

    @property
    def write_throughput(self) -> float:
        return self.writes / self.seconds

    @property
    def write_rate_held(self) -> bool:
        return (
            abs(self.write_throughput - self.write_rate)
            <= HELD_WRITE_RATE_TOLERANCE * self.write_rate
        )

    @property
    def every_stream_invalidated_every_write(self) -> bool:
        return self.invalidations is None or all(
            count == self.writes_total and status == "healthy"
            for count, status in self.invalidations
        )

    def record(self) -> dict[str, object]:
        return asdict(self) | {
            "server_cpu_utilization": self.server_cpu_utilization,
            "throughput": self.throughput,
            "write_throughput": self.write_throughput,
            "write_rate_held": self.write_rate_held,
            "every_stream_invalidated_every_write": (
                self.every_stream_invalidated_every_write
            ),
        }


def load_main(
    uri: str, start: Event, stop: Event, measurements: Connection, seed: NonNegativeInt
) -> None:
    random = Random(seed)
    starts = array("d")
    latencies = array("d")
    with MongoClient[BsonDict](uri) as client:
        collection = client[DATABASE][COLLECTION]
        collection.find_one({"_id": 0})
        start.wait()
        while not stop.is_set():
            value = random.randrange(DOCUMENTS)
            begin = time.monotonic()
            collection.find_one({"value": value})
            latencies.append(time.monotonic() - begin)
            starts.append(begin)
    measurements.send((starts.tobytes(), latencies.tobytes()))


def stream_host_main(uri: str, streams: PositiveInt, commands: Connection) -> None:
    with ExitStack() as stack:
        managers = []
        for _ in range(streams):
            client = stack.enter_context(MongoClient[BsonDict](uri))
            manager = stack.enter_context(
                CacheManager(client, cache_config=CacheConfig(enable_telemetry=True))
            )
            view = manager.get_cached_collection(client[DATABASE][COLLECTION])
            deadline = time.monotonic() + READY_TIMEOUT_SECONDS
            while manager.snapshot().hits == 0:
                if time.monotonic() > deadline:
                    message = "a stream manager never served a cache hit"
                    raise RuntimeError(message)
                view.find_one({"_id": 0})
            managers.append(manager)
        commands.send("ready")
        commands.recv()
        commands.send(
            [
                (
                    manager.stream_cost_snapshot(DATABASE).invalidations,
                    manager.stream_health_snapshot(DATABASE).status.value,
                )
                for manager in managers
            ]
        )
        commands.recv()


def write_loop(
    uri: str, rate: PositiveFloat, stop: threading.Event, acknowledged: list[float]
) -> None:
    random = Random(rate)
    with MongoClient[BsonDict](uri, timeoutMS=WRITE_TIMEOUT_MS) as client:
        collection = client[DATABASE][COLLECTION]
        interval = 1 / rate
        scheduled = time.monotonic()
        while not stop.is_set():
            collection.update_one(
                {"_id": random.randrange(DOCUMENTS)}, {"$inc": {"counter": 1}}
            )
            acknowledged.append(time.monotonic())
            scheduled += interval
            delay = scheduled - time.monotonic()
            if delay > 0:
                stop.wait(delay)


def getmore_count(client: MongoClient[BsonDict]) -> int:
    opcounters = client.admin.command("serverStatus")["opcounters"]
    return int(opcounters["getmore"])


def percentile(ordered: Sequence[float], quantile: float) -> float:
    return ordered[min(int(quantile * len(ordered)), len(ordered) - 1)]


def receive_within(connection: Connection, timeout: PositiveFloat) -> object:
    if not connection.poll(timeout):
        message = "a benchmark child process did not answer in time"
        raise RuntimeError(message)
    return connection.recv()


def reclaim(processes: list[BaseProcess]) -> None:
    reclaim_workers(
        tuple(processes), time.monotonic() + CHILD_TIMEOUT_SECONDS, graceful=True
    )


def block(
    replica_set: IsolatedReplicaSet,
    *,
    streams: NonNegativeInt,
    concurrency: NonNegativeInt,
    write_rate: NonNegativeFloat,
    warm_seconds: NonNegativeFloat,
    duration_seconds: PositiveFloat,
) -> Block:
    context = multiprocessing.get_context("spawn")
    uri = replica_set.uri
    stop_writes = threading.Event()
    acknowledged: list[float] = []
    start, stop = context.Event(), context.Event()
    processes: list[BaseProcess] = []
    with ExitStack() as stack:
        monitor = stack.enter_context(MongoClient[BsonDict](uri))
        stack.callback(reclaim, processes)
        stack.callback(stop.set)
        host = None
        if streams:
            host, child = context.Pipe()
            stack.callback(host.close)
            process = context.Process(
                target=stream_host_main, args=(uri, streams, child)
            )
            process.start()
            processes.append(process)
            child.close()
            if receive_within(host, READY_TIMEOUT_SECONDS) != "ready":
                message = "the stream host did not become ready"
                raise RuntimeError(message)
        receivers = []
        for index in range(concurrency):
            receiver, sender = context.Pipe(duplex=False)
            stack.callback(receiver.close)
            loader = context.Process(
                target=load_main, args=(uri, start, stop, sender, index)
            )
            loader.start()
            processes.append(loader)
            sender.close()
            receivers.append(receiver)
        writer = None
        if write_rate:
            writer = threading.Thread(
                target=write_loop, args=(uri, write_rate, stop_writes, acknowledged)
            )
            writer.start()
            stack.callback(writer.join, CHILD_TIMEOUT_SECONDS)
            stack.callback(stop_writes.set)
        start.set()
        time.sleep(warm_seconds)
        began = time.monotonic()
        cpu_before = replica_set.container_cpu_usage_seconds()
        getmores_before = getmore_count(monitor)
        time.sleep(duration_seconds)
        cpu_after = replica_set.container_cpu_usage_seconds()
        getmores_after = getmore_count(monitor)
        ended = time.monotonic()
        stop.set()
        stop_writes.set()
        if writer is not None:
            writer.join(CHILD_TIMEOUT_SECONDS)
            if writer.is_alive():
                message = "the writer thread did not stop in time"
                raise RuntimeError(message)
        latencies: list[float] = []
        for receiver in receivers:
            raw_starts, raw_latencies = cast(
                "tuple[bytes, bytes]",
                receive_within(receiver, CHILD_TIMEOUT_SECONDS),
            )
            latencies.extend(
                latency
                for begin, latency in zip(
                    array("d", raw_starts), array("d", raw_latencies), strict=True
                )
                if began <= begin < ended
            )
        invalidations = None
        if host is not None:
            time.sleep(DRAIN_SECONDS)
            host.send("report")
            invalidations = cast(
                "list[tuple[int, str]]", receive_within(host, CHILD_TIMEOUT_SECONDS)
            )
            host.send("close")
    ordered = sorted(latencies)
    return Block(
        streams=streams,
        concurrency=concurrency,
        write_rate=write_rate,
        seconds=ended - began,
        server_cpu_seconds=cpu_after - cpu_before,
        getmores=getmores_after - getmores_before,
        reads=len(ordered),
        latency_ms={
            name: percentile(ordered, quantile) * 1_000
            for name, quantile in (("p50", 0.5), ("p95", 0.95), ("p99", 0.99))
        }
        if ordered
        else None,
        writes=sum(began <= moment < ended for moment in acknowledged),
        writes_total=len(acknowledged),
        invalidations=invalidations,
    )


def seed(uri: str) -> None:
    with MongoClient[BsonDict](uri) as client:
        collection = client[DATABASE][COLLECTION]
        collection.drop()
        collection.insert_many(
            {"_id": index, "value": index, "counter": 0, "payload": "x" * 100}
            for index in range(DOCUMENTS)
        )


def calibrate(replica_set: IsolatedReplicaSet) -> list[Block]:
    levels = []
    for concurrency in range(1, MAX_CONCURRENCY + 1):
        level = block(
            replica_set,
            streams=0,
            concurrency=concurrency,
            write_rate=0,
            warm_seconds=WARM_SECONDS,
            duration_seconds=CALIBRATION_SECONDS,
        )
        levels.append(level)
        print(json.dumps(level.record()), flush=True)
        if level.server_cpu_utilization >= TARGET_UTILIZATION:
            break
    return levels


def by_streams(first: Block, second: Block) -> tuple[Block, Block]:
    baseline, streamed = sorted((first, second), key=lambda item: item.streams)
    return baseline, streamed


def summarize(contention: Sequence[Block], idle: Sequence[Block]) -> dict[str, object]:
    pairs = []
    for first, second in zip(contention[::2], contention[1::2], strict=True):
        baseline, streamed = by_streams(first, second)
        assert baseline.latency_ms is not None
        assert streamed.latency_ms is not None
        pairs.append(
            {
                "throughput_change": streamed.throughput / baseline.throughput - 1,
                "p95_change": streamed.latency_ms["p95"] / baseline.latency_ms["p95"]
                - 1,
                "p99_change": streamed.latency_ms["p99"] / baseline.latency_ms["p99"]
                - 1,
                "cpu_utilization_change": streamed.server_cpu_utilization
                - baseline.server_cpu_utilization,
            }
        )
    idle_pairs = []
    for first, second in zip(idle[::2], idle[1::2], strict=True):
        baseline, streamed = by_streams(first, second)
        minutes = streamed.seconds / SECONDS_PER_MINUTE
        base_minutes = baseline.seconds / SECONDS_PER_MINUTE
        idle_pairs.append(
            {
                "cpu_seconds_per_stream_per_minute": (
                    streamed.server_cpu_seconds / minutes
                    - baseline.server_cpu_seconds / base_minutes
                )
                / STREAMS,
                "getmores_per_stream_per_minute": (
                    streamed.getmores / minutes - baseline.getmores / base_minutes
                )
                / STREAMS,
            }
        )
    return {
        "contention_pairs": pairs,
        "idle_pairs": idle_pairs,
        "medians": {
            key: statistics.median(pair[key] for pair in pairs) for key in pairs[0]
        }
        | {
            key: statistics.median(pair[key] for pair in idle_pairs)
            for key in idle_pairs[0]
        },
        "every_stream_invalidated_every_write": all(
            item.every_stream_invalidated_every_write for item in contention
        ),
        "write_rate_held": all(item.write_rate_held for item in contention),
    }


def alternating(
    replica_set: IsolatedReplicaSet,
    *,
    concurrency: NonNegativeInt,
    write_rate: NonNegativeFloat,
    duration_seconds: PositiveFloat,
) -> list[Block]:
    blocks = []
    for index in range(BLOCKS):
        order = (0, STREAMS) if index % 2 == 0 else (STREAMS, 0)
        for streams in order:
            measured = block(
                replica_set,
                streams=streams,
                concurrency=concurrency,
                write_rate=write_rate,
                warm_seconds=WARM_SECONDS,
                duration_seconds=duration_seconds,
            )
            blocks.append(measured)
            print(json.dumps(measured.record()), flush=True)
    return blocks


def campaign() -> dict[str, object]:
    started = datetime.now(UTC).isoformat()
    with IsolatedReplicaSet(LIMITS) as replica_set:
        seed(replica_set.uri)
        with MongoClient[BsonDict](replica_set.uri) as client:
            server_version = client.server_info()["version"]
        levels = calibrate(replica_set)
        write_rate = levels[-1].throughput / READS_PER_WRITE
        contention = alternating(
            replica_set,
            concurrency=levels[-1].concurrency,
            write_rate=write_rate,
            duration_seconds=BLOCK_SECONDS,
        )
        idle = alternating(
            replica_set, concurrency=0, write_rate=0, duration_seconds=IDLE_SECONDS
        )
    return {
        "started": started,
        "revision": _revision(),
        "python": sys.version,
        "pymongo": pymongo.version,
        "server_version": server_version,
        "limits": {"cpus": LIMITS.cpus, "memory": LIMITS.memory},
        "calibration": [level.record() for level in levels],
        "write_rate": write_rate,
        "contention": [item.record() for item in contention],
        "idle": [item.record() for item in idle],
        "summary": summarize(contention, idle),
    }


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Compare a busy MongoDB server's foreground reads with and "
        "without idle cache change streams"
    )
    parser.add_argument("--output", type=Path, required=True)
    output: Path = parser.parse_args(argv).output
    report = campaign()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps(report["summary"], indent=1))


if __name__ == "__main__":
    main()
