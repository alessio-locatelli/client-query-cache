from __future__ import annotations

import multiprocessing
import secrets
import shutil
import tempfile
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest
from pymongo import AsyncMongoClient, MongoClient
from pymongo.monitoring import CommandListener

from client_query_cache._core.config import DEFAULT_MAX_NAMESPACES
from client_query_cache._core.keys import NamespaceId
from client_query_cache._server import SharedCacheConnection
from client_query_cache._shared.attachment import AsyncEndpoint, SyncEndpoint
from client_query_cache._shared.coordinator import OwnerConfig, TransportLimits
from client_query_cache._shared.shared_index import SharedIndexLimits
from client_query_cache._shared.wire import encode_key
from client_query_cache._types import BsonDict, NonNegativeInt
from client_query_cache.asynchronous._shared import (
    SharedCacheManager as AsyncSharedCacheManager,
)
from client_query_cache.synchronous._shared import SharedCacheManager
from development.benchmarks.stream_cost.multiprocess_run import reclaim_workers
from development.benchmarks.stream_cost.shared_cache.owner import owner_main
from development.benchmarks.stream_cost.shared_cache.window import attachment_for

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Callable, Iterator
    from multiprocessing.connection import Connection
    from multiprocessing.process import BaseProcess

    from pymongo.monitoring import (
        CommandFailedEvent,
        CommandStartedEvent,
        CommandSucceededEvent,
    )

    from client_query_cache._shared.adapters import LocalObservation
    from client_query_cache._shared.attachment import (
        AttachmentConfig,
        Message,
    )
    from client_query_cache._shared.diagnostics import (
        SharedBypassReason,
        SharedCacheStatistics,
    )
    from client_query_cache._shared_index import ReaderIndex
    from tests.conftest import DatabaseName, MongoDbUri

type Payload = dict[str, Any]

COLLECTION = "catalogue"
DOCUMENTS = 32
# Idle polls complete every 100 ms, well inside the 600 ms progress expiry.
AWAIT_MS = 100
LIMITS = TransportLimits(
    rpc_deadline_seconds=0.5,
    progress_expiry_seconds=0.6,
    queued_bytes_per_connection=262_144,
    requests_per_connection=256,
    connections=16,
    captures=64,
    capture_seconds=30.0,
    frame_overhead_bytes=65_536,
)
SHARED_INDEX = SharedIndexLimits(
    slots=256,
    arena_bytes=4 * 1024 * 1024,
    namespaces=DEFAULT_MAX_NAMESPACES,
    ring_tokens=1024,
)


_READ_COMMANDS = frozenset({"find", "aggregate", "count", "distinct", "getMore"})


class ReadCommands(CommandListener):
    def __init__(self) -> None:
        self.count: NonNegativeInt = 0

    def started(self, event: CommandStartedEvent) -> None:
        if event.command_name in _READ_COMMANDS:
            self.count += 1

    def succeeded(self, event: CommandSucceededEvent) -> None:
        pass

    def failed(self, event: CommandFailedEvent) -> None:
        pass


@dataclass(slots=True)
class Owner:
    config: OwnerConfig
    control: Connection
    process: BaseProcess
    pid: int

    def request(self, operation: str, **fields: object) -> Payload:
        self.control.send({"op": operation, **fields})
        assert self.control.poll(10)
        return cast("Payload", self.control.recv())

    def observation(self) -> Payload:
        return cast("Payload", self.request("sample")["observation"])

    def entries(self) -> NonNegativeInt:
        return cast("NonNegativeInt", self.observation()["index_entries"]["in_use"])

    def connections(self) -> NonNegativeInt:
        return cast("NonNegativeInt", self.observation()["connections"]["in_use"])

    def captures(self) -> NonNegativeInt:
        return cast("NonNegativeInt", self.request("sample")["captures"])

    def attachment(self, **changes: object) -> AttachmentConfig:
        return replace(attachment_for(self.config), **changes)  # type: ignore[arg-type]

    def connection(self, **changes: object) -> SharedCacheConnection:
        return SharedCacheConnection(self.attachment(**changes))

    def stop(self) -> None:
        if self.process.is_alive():
            self.control.send("close")
            assert self.control.poll(10)
            assert self.control.recv() == {"kind": "closed"}
        self.control.close()
        reclaim_workers((self.process,), time.monotonic() + 10, graceful=True)


class Racing:
    __slots__ = ("_action", "_on_hash", "_value")

    def __init__(
        self, value: object, action: Callable[[], object], *, on_hash: bool = True
    ) -> None:
        self._value = value
        self._action: Callable[[], object] | None = action
        self._on_hash = on_hash

    def _race(self) -> None:
        action, self._action = self._action, None
        if action is not None:
            action()

    def __hash__(self) -> int:
        if self._on_hash:
            self._race()
        return hash(self._value)

    def __eq__(self, other: object) -> bool:
        self._race()
        return other == self._value

    def __ne__(self, other: object) -> bool:
        return other is not self


def wait_for(predicate: Callable[[], bool], timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline, "condition was not reached in time"
        time.sleep(0.02)


class OwnerRequests:
    __slots__ = ("count",)

    def __init__(self) -> None:
        self.count: NonNegativeInt = 0


def count_owner_requests(monkeypatch: pytest.MonkeyPatch) -> OwnerRequests:
    requests = OwnerRequests()
    sync_request = SyncEndpoint.request
    async_request = AsyncEndpoint.request

    def counted(endpoint: SyncEndpoint, message: Message) -> Message | None:
        requests.count += 1
        return sync_request(endpoint, message)

    async def counted_async(
        endpoint: AsyncEndpoint, message: Message
    ) -> Message | None:
        requests.count += 1
        return await async_request(endpoint, message)

    monkeypatch.setattr(SyncEndpoint, "request", counted)
    monkeypatch.setattr(AsyncEndpoint, "request", counted_async)
    return requests


@pytest.fixture
def owner_requests(monkeypatch: pytest.MonkeyPatch) -> OwnerRequests:
    return count_owner_requests(monkeypatch)


class Captures:
    __slots__ = ("obtained", "released")

    def __init__(self) -> None:
        self.obtained: list[object] = []
        self.released: list[object] = []

    def outstanding(self) -> list[object]:
        return [handle for handle in self.obtained if handle not in self.released]


@pytest.fixture
def captures(monkeypatch: pytest.MonkeyPatch) -> Captures:
    ledger = Captures()
    sync_request = SyncEndpoint.request
    async_request = AsyncEndpoint.request
    sync_send = SyncEndpoint.send
    async_send = AsyncEndpoint.send

    def obtained(reply: Message | None) -> Message | None:
        if reply is not None and reply["r"] == "miss" and reply["handle"] is not None:
            ledger.obtained.append(reply["handle"])
        return reply

    def released(message: Message) -> None:
        ledger.released.append(message["handle"])

    def request(endpoint: SyncEndpoint, message: Message) -> Message | None:
        return obtained(sync_request(endpoint, message))

    async def request_async(
        endpoint: AsyncEndpoint, message: Message
    ) -> Message | None:
        return obtained(await async_request(endpoint, message))

    def send(
        endpoint: SyncEndpoint, message: Message, reader: ReaderIndex | None = None
    ) -> None:
        released(message)
        sync_send(endpoint, message, reader)

    def send_async(
        endpoint: AsyncEndpoint, message: Message, reader: ReaderIndex | None = None
    ) -> None:
        released(message)
        async_send(endpoint, message, reader)

    monkeypatch.setattr(SyncEndpoint, "request", request)
    monkeypatch.setattr(AsyncEndpoint, "request", request_async)
    monkeypatch.setattr(SyncEndpoint, "send", send)
    monkeypatch.setattr(AsyncEndpoint, "send", send_async)
    return ledger


def settle(endpoint: SyncEndpoint) -> None:
    assert endpoint.request({"op": "observe"}) is not None


def reason_totals(
    statistics: SharedCacheStatistics,
) -> dict[SharedBypassReason, NonNegativeInt]:
    return {count.reason: count.count for count in statistics.bypass_reasons}


def local_observation(
    manager: SharedCacheManager[Any] | AsyncSharedCacheManager[Any],
) -> LocalObservation:
    observation = manager._observation
    assert observation is not None
    return observation


def ready(manager: SharedCacheManager[BsonDict], database: str) -> None:
    collection = manager[database][COLLECTION]
    wait_for(lambda: collection._cache_ineligibility_reason() is None)


def refresh_metadata(
    exchange: Callable[[Message], Message | None], namespace: NamespaceId
) -> Message | None:
    request = {"ns": [namespace.database, namespace.collection]}
    probe = exchange({"op": "metadata-probe", **request})
    if probe is None or probe["r"] != "probe":
        return probe
    return exchange(
        {
            "op": "metadata",
            **request,
            "probe_token": probe["probe_token"],
        }
    )


def select_identity(
    endpoint: SyncEndpoint,
    manager: SharedCacheManager[BsonDict],
    database: str,
    key: int,
) -> Message | None:
    namespace = NamespaceId(database, COLLECTION)
    metadata = manager._metadata.find(namespace)
    assert metadata is not None
    return endpoint.request(
        {
            "op": "select-identity",
            "ns": [database, COLLECTION],
            "epoch": metadata.checked_epoch,
            "identity": encode_key(key),
            "shape": encode_key(manager[database][COLLECTION]._find_one_default_shape),
        }
    )


@asynccontextmanager
async def async_shared_manager(
    owner: Owner, uri: str
) -> AsyncGenerator[AsyncSharedCacheManager[BsonDict]]:
    client = AsyncMongoClient[BsonDict](uri)
    try:
        async with AsyncSharedCacheManager(client, owner.connection()) as manager:
            yield manager
    finally:
        await client.close()


@pytest.fixture
def open_manager() -> Iterator[Callable[..., SharedCacheManager[BsonDict]]]:
    managers: list[SharedCacheManager[BsonDict]] = []

    def open_manager(
        client: MongoClient[BsonDict], owner: Owner
    ) -> SharedCacheManager[BsonDict]:
        manager = SharedCacheManager(client, owner.connection())
        managers.append(manager)
        return manager

    yield open_manager
    for manager in managers:
        manager.close()


@pytest.fixture
def open_endpoint() -> Iterator[Callable[[Owner], SyncEndpoint]]:
    endpoints: list[SyncEndpoint] = []

    def open_endpoint(owner: Owner) -> SyncEndpoint:
        endpoint = SyncEndpoint(owner.attachment())
        endpoints.append(endpoint)
        return endpoint

    yield open_endpoint
    for endpoint in endpoints:
        endpoint.close()


@pytest.fixture
def seeded_database(
    mongodb_uri: MongoDbUri, cached_database_name: DatabaseName
) -> Iterator[str]:
    with MongoClient[BsonDict](mongodb_uri) as client:
        client[cached_database_name][COLLECTION].insert_many(
            {"_id": index, "payload": f"value-{index}", "revision": 0}
            for index in range(DOCUMENTS)
        )
        yield cached_database_name
        client.drop_database(cached_database_name)


@pytest.fixture
def socket_directory() -> Iterator[Path]:
    directory = Path(tempfile.mkdtemp(prefix="sc-"))
    yield directory
    shutil.rmtree(directory)


@pytest.fixture(params=[True], ids=["enabled"])
def telemetry_enabled(request: pytest.FixtureRequest) -> bool:
    assert isinstance(request.param, bool)
    return request.param


@pytest.fixture
def start_owner(
    mongodb_uri: MongoDbUri,
    seeded_database: str,
    socket_directory: Path,
    telemetry_enabled: bool,
) -> Iterator[Callable[..., Owner]]:
    owners: list[Owner] = []
    capability = secrets.token_bytes(32)

    def start(
        *,
        max_entry_bytes: int = 1024 * 1024,
        budget_bytes: int = 8 * 1024 * 1024,
        shared_index: SharedIndexLimits = SHARED_INDEX,
        **limits: object,
    ) -> Owner:
        config = OwnerConfig(
            socket_path=str(socket_directory / "owner.sock"),
            capability=capability,
            mongodb_uri=mongodb_uri,
            client_options={
                "directConnection": True,
                "serverSelectionTimeoutMS": 10_000,
            },
            databases=(seeded_database,),
            budget_bytes=budget_bytes,
            max_entry_bytes=max_entry_bytes,
            max_await_time_ms=AWAIT_MS,
            limits=replace(LIMITS, **limits),  # type: ignore[arg-type]
            enable_telemetry=telemetry_enabled,
            shared_index=shared_index,
        )
        context = multiprocessing.get_context("spawn")
        parent, child = context.Pipe()
        process = context.Process(target=owner_main, args=(config, child))
        process.start()
        child.close()
        assert parent.poll(30)
        ready = cast("Payload", parent.recv())
        if ready["kind"] == "failure":
            process.join(10)
            parent.close()
            raise RuntimeError(ready["error"])
        owner = Owner(config, parent, process, ready["pid"])
        owners.append(owner)
        return owner

    yield start
    for owner in owners:
        owner.stop()
