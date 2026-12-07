from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

import bson

from client_query_cache._core.keys import NamespaceId
from client_query_cache._shared.adapters import STALE_METADATA
from client_query_cache._shared.attachment import AsyncEndpoint
from client_query_cache._shared.wire import encode_key
from client_query_cache._types import NonNegativeFloat, NonNegativeInt
from development.benchmarks.stream_cost.shared_cache.safety import local_key

if TYPE_CHECKING:
    from multiprocessing.connection import Connection

    from client_query_cache._shared.adapters import LocalObservation
    from client_query_cache._shared.coordinator import Message
    from client_query_cache._shared_index import ReaderIndex
    from client_query_cache._types import BsonDict
    from client_query_cache.asynchronous._shared import (
        SharedCacheManager as AsyncSharedCacheManager,
    )
    from client_query_cache.synchronous._shared import SharedCacheManager
    from development.benchmarks.stream_cost.shared_cache.worker import (
        Payload,
        WorkerSpec,
    )


def observation(
    manager: SharedCacheManager[BsonDict] | AsyncSharedCacheManager[BsonDict],
) -> LocalObservation:
    recorded = manager._observation
    assert recorded is not None
    return recorded


def selection(
    manager: SharedCacheManager[BsonDict] | AsyncSharedCacheManager[BsonDict],
    spec: WorkerSpec,
) -> Payload:
    namespace = NamespaceId(spec.database, spec.collection)
    metadata = manager._metadata.find(namespace)
    assert metadata is not None
    return {
        "op": "select-identity",
        "ns": [spec.database, spec.collection],
        "epoch": metadata.checked_epoch,
        "identity": encode_key(len(spec.keys)),
        "shape": encode_key(
            manager[spec.database][spec.collection]._find_one_default_shape
        ),
    }


@dataclass(frozen=True, slots=True)
class LocalSelection:
    reader: ReaderIndex
    database_slot: NonNegativeInt
    slot: NonNegativeInt
    epoch: NonNegativeInt
    shape: bytes
    keys: tuple[bytes, ...]

    @classmethod
    def prepare(
        cls,
        manager: SharedCacheManager[BsonDict] | AsyncSharedCacheManager[BsonDict],
        spec: WorkerSpec,
    ) -> LocalSelection | None:
        namespace = NamespaceId(spec.database, spec.collection)
        local = manager._local
        assignment = manager._slots.find(namespace)
        metadata = manager._metadata.find(namespace)
        if local is None or assignment is None or metadata is None:
            return None
        database_slot, slot, _incarnation = assignment
        return cls(
            local.reader,
            database_slot,
            slot,
            metadata.checked_epoch,
            manager._keys.encode(
                manager[spec.database][spec.collection]._find_one_default_shape
            ),
            tuple(local_key(key) for key in spec.keys),
        )


@dataclass(slots=True)
class LocalTraffic:
    active: bool = False
    sweeps: NonNegativeInt = 0
    hits: NonNegativeInt = 0
    misses: NonNegativeInt = 0
    last_hit: NonNegativeFloat = 0.0
    selection: LocalSelection | None = None

    def prepare(
        self,
        manager: SharedCacheManager[BsonDict] | AsyncSharedCacheManager[BsonDict],
        spec: WorkerSpec,
    ) -> None:
        self.selection = LocalSelection.prepare(manager, spec)
        assert self.selection is not None

    def step(self) -> None:
        selection = self.selection
        assert selection is not None
        for key in selection.keys:
            if (
                selection.reader.lookup(
                    selection.database_slot,
                    selection.slot,
                    selection.epoch,
                    key,
                    selection.shape,
                )
                is None
            ):
                self.misses += 1
            else:
                self.hits += 1
                self.last_hit = time.monotonic()
        self.sweeps += 1


def local_snapshot(
    manager: SharedCacheManager[BsonDict] | AsyncSharedCacheManager[BsonDict],
    spec: WorkerSpec,
) -> Payload:
    local = manager._local
    selection = LocalSelection.prepare(manager, spec)
    return {
        "kind": "probe",
        "index": spec.index,
        "resident_keys": 0
        if selection is None
        else sum(
            selection.reader.lookup(
                selection.database_slot,
                selection.slot,
                selection.epoch,
                key,
                selection.shape,
            )
            is not None
            for key in selection.keys
        ),
        "incarnation": None if local is None else local.incarnation,
        "monotonic": time.monotonic(),
    }


def traffic_command(
    operation: str,
    traffic: LocalTraffic,
    manager: SharedCacheManager[BsonDict] | AsyncSharedCacheManager[BsonDict],
    spec: WorkerSpec,
) -> Payload:
    if operation == "traffic-start":
        traffic.prepare(manager, spec)
        traffic.active = True
        traffic.step()
    else:
        traffic.active = False
    return {
        "kind": "probe",
        "index": spec.index,
        "active": traffic.active,
        "sweeps": traffic.sweeps,
        "hits": traffic.hits,
        "misses": traffic.misses,
        "last_hit": traffic.last_hit,
    }


def probe_keys(spec: WorkerSpec, request: Payload) -> tuple[NonNegativeInt, ...]:
    if request["op"] in {"prime", "detect"}:
        return spec.keys
    if "key" in request:
        key = request["key"]
        assert isinstance(key, int)
        return (key,)
    return spec.keys[:1]


def snapshot(
    manager: SharedCacheManager[BsonDict] | AsyncSharedCacheManager[BsonDict],
    spec: WorkerSpec,
    *,
    eligible: bool,
    hits_before: NonNegativeInt,
    exhaustive: bool,
    evidence: ReadEvidence,
) -> Payload:
    local = manager._local
    return {
        "kind": "probe",
        "index": spec.index,
        "model": spec.model,
        "eligible": eligible,
        "hit": observation(manager).hits > hits_before,
        "hit_at": evidence.first_hit,
        "last_hit_at": evidence.last_hit,
        "unsafe_hit": evidence.unsafe_hit,
        "resident_keys": local_snapshot(manager, spec)["resident_keys"]
        if exhaustive
        else None,
        "detached": local is not None and local.reader.detached,
        "incarnation": manager._endpoint.incarnation,
        "monotonic": time.monotonic(),
    }


class Discards:
    __slots__ = ("count",)

    def __init__(self) -> None:
        self.count: NonNegativeInt = 0
        send = AsyncEndpoint.send

        def counted(
            endpoint: AsyncEndpoint,
            message: Message,
            reader: ReaderIndex | None = None,
        ) -> None:
            if message["op"] == "discard":
                self.count += 1
            send(endpoint, message, reader)

        AsyncEndpoint.send = counted  # type: ignore[method-assign,assignment]


def admit(
    manager: SharedCacheManager[BsonDict], spec: WorkerSpec, handle: object
) -> Payload:
    endpoint = manager._endpoint
    connected = endpoint.request({"op": "observe"}) is not None
    connection = endpoint._leased()
    endpoint.send({"op": "admit", "handle": handle, "value": bson.encode({"v": {}})})
    reply = endpoint.request(selection(manager, spec))
    if reply is not None and reply["r"] == "miss" and reply["handle"] is not None:
        endpoint.send({"op": "discard", "handle": reply["handle"]})
    return {
        "kind": "sent",
        "processed": connected
        and reply is not None
        and endpoint._leased() is connection,
    }


@dataclass(slots=True)
class ReadEvidence:
    first_hit: NonNegativeFloat | None = None
    last_hit: NonNegativeFloat | None = None
    unsafe_hit: bool = False

    def observe(
        self, before: NonNegativeInt, after: NonNegativeInt, *, eligible: bool
    ) -> None:
        if after > before:
            self.last_hit = time.monotonic()
            if self.first_hit is None:
                self.first_hit = self.last_hit
            self.unsafe_hit |= not eligible


def worker_eligible(
    manager: SharedCacheManager[BsonDict] | AsyncSharedCacheManager[BsonDict],
    namespace: NamespaceId,
) -> bool:
    metadata = manager._metadata.find(namespace)
    if metadata is None:
        return False
    return metadata is not STALE_METADATA and metadata.bypass_reason is None


def verify_document(document: BsonDict | None, revision: NonNegativeInt) -> None:
    if document is None or document["revision"] != revision:
        raise LookupError("fault probe returned a missing or stale revision")


def stress_reads(
    connection: Connection,
    spec: WorkerSpec,
    manager: SharedCacheManager[BsonDict] | AsyncSharedCacheManager[BsonDict],
) -> bool:
    namespace = NamespaceId(spec.database, spec.collection)
    assignment = manager._slots.find(namespace)
    metadata = manager._metadata.find(namespace)
    assert assignment is not None
    assert metadata is not None
    database_slot, slot, _incarnation = assignment
    epoch = metadata.checked_epoch
    local = manager._local
    assert local is not None
    observed: dict[NonNegativeInt, set[bytes]] = {key: set() for key in spec.keys}
    reads = 0
    shape = encode_key("fault-stress")
    keys = tuple((key, local_key(key)) for key in spec.keys)
    connection.send({"kind": "reading"})
    while not connection.poll():
        for key, encoded in keys:
            payload = local.reader.lookup(database_slot, slot, epoch, encoded, shape)
            if payload is not None:
                observed[key].add(payload)
                reads += 1
    if connection.recv() == "close":
        return False
    connection.send({"observed": observed, "reads": reads})
    return True


def sync_fault_worker(
    connection: Connection,
    spec: WorkerSpec,
    manager: SharedCacheManager[BsonDict],
) -> None:
    connection.send({"kind": "attached"})
    collection = manager[spec.database][spec.collection]
    namespace = NamespaceId(spec.database, spec.collection)
    traffic = LocalTraffic()
    while True:
        if traffic.active:
            traffic.step()
            if not connection.poll():
                continue
        request = connection.recv()
        if request == "close":
            break
        operation = request["op"]
        if operation in {"traffic-start", "traffic-stop"}:
            connection.send(traffic_command(operation, traffic, manager, spec))
            continue
        if operation == "local-only":
            connection.send(local_snapshot(manager, spec))
            continue
        if operation == "stress":
            if not stress_reads(connection, spec, manager):
                break
            continue
        if operation == "capture":
            connection.send(manager._endpoint.request(selection(manager, spec)))
            continue
        if operation == "admit":
            connection.send(admit(manager, spec, request["handle"]))
            continue
        hits = observation(manager).hits
        evidence = ReadEvidence()
        eligible = False
        keys = probe_keys(spec, request)
        for key in keys:
            before = observation(manager).hits
            verify_document(collection.find_one({"_id": key}), request["revision"])
            eligible = worker_eligible(manager, namespace)
            evidence.observe(before, observation(manager).hits, eligible=eligible)
        connection.send(
            snapshot(
                manager,
                spec,
                eligible=eligible,
                hits_before=hits,
                exhaustive=operation in {"prime", "detect"},
                evidence=evidence,
            )
        )


async def async_fault_worker(
    connection: Connection,
    spec: WorkerSpec,
    manager: AsyncSharedCacheManager[BsonDict],
) -> None:
    connection.send({"kind": "attached"})
    collection = manager[spec.database][spec.collection]
    namespace = NamespaceId(spec.database, spec.collection)
    traffic = LocalTraffic()
    discards = Discards()
    while True:
        if traffic.active:
            traffic.step()
            await asyncio.sleep(0)
            if not connection.poll():
                continue
        request = await asyncio.to_thread(connection.recv)
        if request == "close":
            break
        operation = request["op"]
        if operation in {"traffic-start", "traffic-stop"}:
            connection.send(traffic_command(operation, traffic, manager, spec))
            continue
        if operation == "local-only":
            connection.send(local_snapshot(manager, spec))
            continue
        if operation == "stress":
            if not await asyncio.to_thread(stress_reads, connection, spec, manager):
                break
            continue
        if operation == "cancel":
            before = discards.count
            pending = asyncio.create_task(
                manager._endpoint.request(selection(manager, spec))
            )
            await asyncio.sleep(0.05)
            pending.cancel()
            try:
                await pending
            except asyncio.CancelledError:
                pass
            connection.send({"cancelled": True, "discards_before": before})
            continue
        hits = observation(manager).hits
        evidence = ReadEvidence()
        eligible = False
        keys = probe_keys(spec, request)
        for key in keys:
            before = observation(manager).hits
            verify_document(
                await collection.find_one({"_id": key}), request["revision"]
            )
            eligible = worker_eligible(manager, namespace)
            evidence.observe(before, observation(manager).hits, eligible=eligible)
        connection.send(
            snapshot(
                manager,
                spec,
                eligible=eligible,
                hits_before=hits,
                exhaustive=operation in {"prime", "detect"},
                evidence=evidence,
            )
            | {"discards": discards.count}
        )
