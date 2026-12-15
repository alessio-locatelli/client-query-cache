from __future__ import annotations

import argparse
import json
import logging
import multiprocessing
import sys
import threading
import time
from contextlib import ExitStack
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import pymongo
from pymongo import MongoClient, monitoring
from pymongo.errors import PyMongoError
from pymongo.write_concern import WriteConcern

from client_query_cache import (
    CacheConfig,
    CacheManager,
    SharedCacheManager,
    SharedCacheServer,
)
from client_query_cache._types import (
    BsonDict,
    NonEmptyStr,
    NonNegativeFloat,
    NonNegativeInt,
    PositiveFloat,
)
from development.benchmarks.stream_cost.compression_run import _revision
from development.benchmarks.stream_cost.multiprocess_run import reclaim_workers
from development.benchmarks.stream_cost.shared_cache.owner import (
    ChangeStreamFaultProxy,
    FaultableProxy,
    proxy_config_for,
    proxy_for,
)
from development.benchmarks.stream_cost.topology import (
    IsolatedReplicaSet,
    ResourceLimits,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from multiprocessing.connection import Connection
    from multiprocessing.process import BaseProcess

    from pymongo.monitoring import (
        CommandFailedEvent,
        CommandStartedEvent,
        CommandSucceededEvent,
    )

    from client_query_cache import (
        CachedCollection,
        SharedCacheConnection,
        SharedCachedCollection,
    )


@dataclass(frozen=True, slots=True)
class Variant:
    manager: Literal["local", "shared"]
    fault: Literal["client", "stream"]
    options: NonEmptyStr | None = None


DOCUMENT_ID = "probe"
COLLECTION = "probe"
LIMITS = ResourceLimits(cpus=1.0, memory="1g")
VARIANTS: dict[str, Variant] = {
    "local-default": Variant("local", "client"),
    "local-timeoutms": Variant("local", "client", "&timeoutMS=2000"),
    "local-sockettimeout": Variant("local", "client", "&socketTimeoutMS=5000"),
    "local-stream-only": Variant("local", "stream"),
    "shared-default": Variant("shared", "client"),
    "shared-stream-only": Variant("shared", "stream"),
}
OBSERVED_COMMANDS = frozenset({"find", "aggregate", "getMore", "killCursors"})
WRITE_INTERVAL_SECONDS = 0.1
POLL_INTERVAL_SECONDS = 0.01
WARM_REVISION = 20
WARM_TIMEOUT_SECONDS = 60.0
DEADLINE_SECONDS = 120.0
STREAM_FAULT_SECONDS = 15.0
RESOLVED_GRACE_SECONDS = 10.0
RECEIVE_INTERVAL_SECONDS = 0.05
WRITE_TIMEOUT_MS = 10_000


@dataclass(slots=True)
class Invocation:
    sequence: NonNegativeInt
    start: NonNegativeFloat
    end: NonNegativeFloat | None = None
    outcome: str | None = None
    revision: NonNegativeInt | None = None
    find_started: bool = False


@dataclass(slots=True)
class Observation:
    pause: NonNegativeFloat | None = None
    pause_wall_clock: NonNegativeFloat | None = None
    lifted: NonNegativeFloat | None = None
    stopped: NonNegativeFloat | None = None
    end_reason: str | None = None
    invocations: list[Invocation] = field(default_factory=list)
    commands: list[tuple[float, str, str]] = field(default_factory=list)
    health: list[tuple[float, str]] = field(default_factory=list)
    acknowledgements: list[tuple[int, float]] = field(default_factory=list)


class Sender:
    __slots__ = ("_connection", "_lock", "sequence")

    def __init__(self, connection: Connection) -> None:
        self._connection = connection
        self._lock = threading.Lock()
        self.sequence = 0

    def send(self, message: tuple[object, ...]) -> None:
        with self._lock:
            self._connection.send(message)


class CommandRecorder(monitoring.CommandListener):
    def __init__(self, sender: Sender) -> None:
        self._sender = sender
        self.finds = 0

    def _record(self, phase: str, name: str) -> None:
        if name in OBSERVED_COMMANDS:
            self._sender.send(
                ("command", self._sender.sequence, time.monotonic(), phase, name)
            )

    def started(self, event: CommandStartedEvent) -> None:
        if event.command_name == "find":
            self.finds += 1
        self._record("started", event.command_name)

    def succeeded(self, event: CommandSucceededEvent) -> None:
        self._record("succeeded", event.command_name)

    def failed(self, event: CommandFailedEvent) -> None:
        self._record("failed", event.command_name)


def reader_main(
    uri: str,
    database: str,
    connection: SharedCacheConnection | None,
    events: Connection,
    log_path: Path,
) -> None:
    logging.basicConfig(
        filename=log_path,
        level=logging.DEBUG,
        format="%(created).6f %(name)s %(levelname)s %(message)s",
    )
    logging.getLogger(__name__).info(
        "clock wall=%f monotonic=%f", time.time(), time.monotonic()
    )
    sender = Sender(events)
    recorder = CommandRecorder(sender)
    with ExitStack() as stack:
        client = stack.enter_context(
            MongoClient[BsonDict](uri, event_listeners=[recorder])
        )
        local: CacheManager[BsonDict] | None = None
        view: CachedCollection[BsonDict] | SharedCachedCollection[BsonDict]
        if connection is None:
            local = stack.enter_context(
                CacheManager(client, cache_config=CacheConfig(enable_telemetry=True))
            )
            view = local.get_cached_collection(client[database][COLLECTION])
        else:
            shared = stack.enter_context(SharedCacheManager(client, connection))
            view = shared.get_cached_collection(client[database][COLLECTION])
        health = None
        while True:
            sender.sequence += 1
            before = recorder.finds
            sender.send(("start", sender.sequence, time.monotonic()))
            try:
                document = view.find_one({"_id": DOCUMENT_ID})
            except PyMongoError as error:
                sender.send(
                    (
                        "end",
                        sender.sequence,
                        time.monotonic(),
                        type(error).__name__,
                        None,
                    )
                )
            else:
                assert document is not None
                outcome = "hit" if recorder.finds == before else "miss"
                sender.send(
                    (
                        "end",
                        sender.sequence,
                        time.monotonic(),
                        outcome,
                        document["revision"],
                    )
                )
            if local is not None:
                status = local.stream_health_snapshot(database).status.value
                if status != health:
                    health = status
                    sender.send(("health", time.monotonic(), status))
            time.sleep(POLL_INTERVAL_SECONDS)


def write_loop(
    uri: str,
    database: str,
    stop: threading.Event,
    acknowledgements: list[tuple[int, float]],
) -> None:
    with MongoClient[BsonDict](uri, timeoutMS=WRITE_TIMEOUT_MS) as client:
        collection = client[database].get_collection(
            COLLECTION, write_concern=WriteConcern("majority")
        )
        revision = 0
        while not stop.wait(WRITE_INTERVAL_SECONDS):
            revision += 1
            collection.update_one(
                {"_id": DOCUMENT_ID}, {"$set": {"revision": revision}}
            )
            acknowledgements.append((revision, time.monotonic()))


def reclaim_reader(reader: BaseProcess) -> None:
    reclaim_workers(
        (reader,), time.monotonic() + WRITE_TIMEOUT_MS / 1_000, graceful=False
    )


def join_writer(writer: threading.Thread) -> None:
    writer.join(WRITE_TIMEOUT_MS / 1_000)
    if writer.is_alive():
        message = "the writer thread did not stop in time"
        raise RuntimeError(message)


def receive(observation: Observation, message: tuple[object, ...]) -> None:
    kind = message[0]
    if kind == "start":
        _, sequence, start = message
        assert isinstance(sequence, int)
        assert isinstance(start, float)
        observation.invocations.append(Invocation(sequence, start))
    elif kind == "end":
        _, sequence, end, outcome, revision = message
        invocation = observation.invocations[-1]
        assert invocation.sequence == sequence
        assert isinstance(end, float)
        assert isinstance(outcome, str)
        assert revision is None or isinstance(revision, int)
        invocation.end, invocation.outcome, invocation.revision = end, outcome, revision
    elif kind == "command":
        _, sequence, moment, phase, name = message
        assert isinstance(moment, float)
        assert isinstance(phase, str)
        assert isinstance(name, str)
        observation.commands.append((moment, phase, name))
        current = observation.invocations[-1] if observation.invocations else None
        if (
            name == "find"
            and phase == "started"
            and current is not None
            and current.sequence == sequence
        ):
            current.find_started = True
    else:
        _, moment, status = message
        assert isinstance(moment, float)
        assert isinstance(status, str)
        observation.health.append((moment, status))


def receive_next(receiver: Connection, observation: Observation) -> None:
    try:
        message = receiver.recv()
    except EOFError:
        error = "the reader process exited; see its log"
        raise RuntimeError(error) from None
    receive(observation, message)


def outdated(observation: Observation, invocation: Invocation) -> bool:
    if invocation.revision is None:
        return False
    return any(
        revision > invocation.revision and acknowledged < invocation.start
        for revision, acknowledged in observation.acknowledgements
    )


def stale(observation: Observation, invocation: Invocation) -> bool:
    return invocation.outcome == "hit" and outdated(observation, invocation)


def first_hit_after_lift(observation: Observation) -> Invocation | None:
    lifted = observation.lifted
    assert lifted is not None
    return next(
        (
            invocation
            for invocation in observation.invocations
            if invocation.start > lifted
            and invocation.end is not None
            and invocation.outcome == "hit"
        ),
        None,
    )


def fallback_after_pause(observation: Observation) -> Invocation | None:
    assert observation.pause is not None
    return next(
        (
            invocation
            for invocation in observation.invocations
            if invocation.start > observation.pause
            and invocation.end is not None
            and invocation.outcome != "hit"
        ),
        None,
    )


def analyze(observation: Observation) -> dict[str, object]:
    pause = observation.pause
    assert pause is not None
    assert observation.stopped is not None
    lifted = observation.lifted
    after = [item for item in observation.invocations if item.start > pause]
    during = [item for item in after if lifted is None or item.start < lifted]
    recovered = (
        [] if lifted is None else [item for item in after if item.start > lifted]
    )
    stale_hits = [item for item in during if stale(observation, item)]
    last_stale = stale_hits[-1] if stale_hits else None
    fallbacks = [
        item for item in during if item.end is not None and item.outcome != "hit"
    ]
    first_recovered_hit = next(
        (item for item in recovered if item.outcome == "hit"), None
    )
    lift_revision = max(
        (
            revision
            for revision, acknowledged in observation.acknowledgements
            if lifted is not None and acknowledged < lifted
        ),
        default=0,
    )
    first_fallback = fallbacks[0] if fallbacks else None
    unfinished = next((item for item in after if item.end is None), None)
    censoring = []
    if observation.end_reason == "deadline":
        completed = [item for item in after if item.end is not None]
        if completed and completed[-1] is last_stale:
            censoring.append(
                {
                    "kind": "stale-hits",
                    "lower_bound_seconds": observation.stopped - pause,
                }
            )
        if unfinished is not None:
            censoring.append(
                {
                    "kind": "fallback" if unfinished.find_started else "unresolved",
                    "lower_bound_seconds": observation.stopped - unfinished.start,
                }
            )
    value_staleness = None
    if last_stale is not None:
        assert last_stale.end is not None
        assert last_stale.revision is not None
        first_missed = min(
            acknowledged
            for revision, acknowledged in observation.acknowledgements
            if revision > last_stale.revision
        )
        value_staleness = last_stale.end - first_missed
    outcomes: dict[str, int] = {}
    for item in fallbacks:
        assert item.outcome is not None
        outcomes[item.outcome] = outcomes.get(item.outcome, 0) + 1
    return {
        "end_reason": observation.end_reason,
        "pause_wall_clock": observation.pause_wall_clock,
        "observed_seconds": observation.stopped - pause,
        "stale_hits_after_pause": len(stale_hits),
        "last_stale_hit_after_pause_seconds": (
            last_stale.end - pause if last_stale and last_stale.end else None
        ),
        "value_staleness_seconds": value_staleness,
        "first_fallback_start_after_pause_seconds": (
            first_fallback.start - pause if first_fallback else None
        ),
        "first_fallback_latency_seconds": (
            first_fallback.end - first_fallback.start
            if first_fallback and first_fallback.end
            else None
        ),
        "fallback_outcomes": outcomes,
        "fallback_latency_max_seconds": max(
            (item.end - item.start for item in fallbacks if item.end), default=None
        ),
        "successful_misses_after_last_stale_hit": sum(
            item.outcome == "miss"
            and (last_stale is None or item.start > last_stale.start)
            for item in fallbacks
        ),
        "outdated_fallback_reads": sum(
            outdated(observation, item) for item in fallbacks
        ),
        "lifted_after_pause_seconds": None if lifted is None else lifted - pause,
        "pre_lift_hits_after_lift": sum(
            item.outcome == "hit"
            and item.revision is not None
            and item.revision < lift_revision
            for item in recovered
        ),
        "first_hit_after_lift_seconds": (
            first_recovered_hit.start - lifted
            if first_recovered_hit is not None and lifted is not None
            else None
        ),
        "censoring": censoring,
        "health_after_pause": [
            (moment - pause, status)
            for moment, status in observation.health
            if moment > pause
        ],
        "commands_after_pause": [
            (moment - pause, phase, name)
            for moment, phase, name in observation.commands
            if moment > pause and name != "find"
        ],
    }


def watch(
    receiver: Connection,
    observation: Observation,
    deadline_seconds: PositiveFloat,
    grace_seconds: PositiveFloat,
    *,
    pause: Callable[[], None],
    lift: Callable[[], None] | None,
    fault_seconds: PositiveFloat,
) -> None:
    warm_deadline = time.monotonic() + WARM_TIMEOUT_SECONDS
    while observation.pause is None:
        if time.monotonic() > warm_deadline:
            message = "the reader never served invalidated hits before the pause"
            raise RuntimeError(message)
        if receiver.poll(RECEIVE_INTERVAL_SECONDS):
            receive_next(receiver, observation)
        latest = observation.invocations[-1] if observation.invocations else None
        if (
            latest is not None
            and latest.outcome == "hit"
            and latest.revision is not None
            and latest.revision >= WARM_REVISION
        ):
            pause()
            observation.pause = time.monotonic()
            observation.pause_wall_clock = time.time()
    while True:
        now = time.monotonic()
        if now > observation.pause + deadline_seconds:
            observation.end_reason = "deadline"
            break
        if (
            lift is not None
            and observation.lifted is None
            and now > observation.pause + fault_seconds
        ):
            lift()
            observation.lifted = time.monotonic()
        if lift is None:
            settled = fallback_after_pause(observation)
        elif observation.lifted is None:
            settled = None
        else:
            settled = first_hit_after_lift(observation)
        if settled is not None:
            assert settled.end is not None
            if now > settled.end + grace_seconds:
                observation.end_reason = "resolved" if lift is None else "recovered"
                break
        if receiver.poll(RECEIVE_INTERVAL_SECONDS):
            receive_next(receiver, observation)
    while receiver.poll():
        receive_next(receiver, observation)
    observation.stopped = time.monotonic()


def repetition(
    uri: str,
    variant: str,
    index: NonNegativeInt,
    log_path: Path,
    *,
    deadline_seconds: PositiveFloat = DEADLINE_SECONDS,
    grace_seconds: PositiveFloat = RESOLVED_GRACE_SECONDS,
    fault_seconds: PositiveFloat = STREAM_FAULT_SECONDS,
) -> dict[str, object]:
    context = multiprocessing.get_context("spawn")
    database = f"stream_stall_{variant.replace('-', '_')}_{index}"
    observation = Observation()
    stop = threading.Event()
    selected = VARIANTS[variant]
    with ExitStack() as stack:
        setup = stack.enter_context(MongoClient[BsonDict](uri))
        collection = setup[database].get_collection(
            COLLECTION, write_concern=WriteConcern("majority")
        )
        collection.insert_one({"_id": DOCUMENT_ID, "revision": 0})
        stack.callback(setup.drop_database, database)
        lift: Callable[[], None] | None = None
        if selected.fault == "stream":
            stream_proxy = stack.enter_context(
                ChangeStreamFaultProxy(proxy_config_for(uri))
            )
            proxy: FaultableProxy = stream_proxy
            pause = stream_proxy.pause_change_streams
            lift = stream_proxy.resume
        else:
            proxy = stack.enter_context(proxy_for(uri))
            pause = proxy.pause
        proxied = f"mongodb://127.0.0.1:{proxy.local_port}/?directConnection=true"
        connection = None
        reader_uri = proxied if selected.options is None else proxied + selected.options
        if selected.manager == "shared":
            server = stack.enter_context(SharedCacheServer(proxied, (database,)))
            connection = server.connection
            reader_uri = uri
        stack.callback(proxy.resume)
        receiver, sender = context.Pipe(duplex=False)
        reader = context.Process(
            target=reader_main,
            args=(reader_uri, database, connection, sender, log_path),
        )
        reader.start()
        sender.close()
        stack.callback(reclaim_reader, reader)
        writer = threading.Thread(
            target=write_loop, args=(uri, database, stop, observation.acknowledgements)
        )
        writer.start()
        stack.callback(join_writer, writer)
        stack.callback(stop.set)
        watch(
            receiver,
            observation,
            deadline_seconds,
            grace_seconds,
            pause=pause,
            lift=lift,
            fault_seconds=fault_seconds,
        )
    return (
        {"variant": variant, "repetition": index, "log": log_path.as_posix()}
        | analyze(observation)
        | {
            "invocations_after_pause": [
                asdict(item)
                for item in observation.invocations
                if observation.pause is not None and item.start > observation.pause - 1
            ],
            "acknowledgements_after_pause": [
                (revision, acknowledged)
                for revision, acknowledged in observation.acknowledgements
                if observation.pause is not None
                and acknowledged > observation.pause - 1
            ],
        }
    )


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Observe cached reads while a change stream stops delivering "
        "events without an error"
    )
    parser.add_argument("--variants", nargs="+", choices=VARIANTS, default=[*VARIANTS])
    parser.add_argument("--repetitions", type=int, default=5)
    parser.add_argument("--deadline-seconds", type=float, default=DEADLINE_SECONDS)
    parser.add_argument("--output-dir", type=Path, required=True)
    arguments = parser.parse_args(argv)
    arguments.output_dir.mkdir(parents=True, exist_ok=True)
    repetitions = []
    started = datetime.now(UTC).isoformat()
    with IsolatedReplicaSet(LIMITS) as replica_set:
        for index in range(arguments.repetitions):
            for variant in arguments.variants:
                observed = repetition(
                    replica_set.uri,
                    variant,
                    index,
                    arguments.output_dir / f"{variant}-{index}.log",
                    deadline_seconds=arguments.deadline_seconds,
                )
                repetitions.append(observed)
                summary = {
                    key: value
                    for key, value in observed.items()
                    if key
                    not in {
                        "invocations_after_pause",
                        "commands_after_pause",
                        "acknowledgements_after_pause",
                    }
                }
                print(json.dumps(summary), flush=True)
    (arguments.output_dir / "results.json").write_text(
        json.dumps(
            {
                "started": started,
                "revision": _revision(),
                "python": sys.version,
                "pymongo": pymongo.version,
                "results": repetitions,
            },
            indent=1,
        ),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
