from __future__ import annotations

import asyncio
import errno
import socket
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, TypedDict
from unittest.mock import AsyncMock, Mock

import pytest

from client_query_cache._core.codec import encode_value
from client_query_cache._shared import attachment
from client_query_cache._shared.attachment import (
    AsyncEndpoint,
    EndpointCounters,
    SyncEndpoint,
    _SyncConnection,
)
from client_query_cache._shared.wire import (
    LENGTH_BYTES,
    PROTOCOL_VERSION,
    ProtocolError,
    encode_frame,
    encode_key,
)
from client_query_cache._shared_index import ReaderIndex
from development.benchmarks.stream_cost.shared_cache.protocol import Registration
from development.benchmarks.stream_cost.shared_cache.window import (
    attachment_for,
    owner_config,
)

pytestmark = pytest.mark.unit

_REPLY_FRAME = encode_frame({"v": PROTOCOL_VERSION, "id": 1, "r": "ok"})
_RECEIVE_TIMEOUT_SECONDS = 5.0

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Iterator

    from client_query_cache._shared.attachment import AttachmentConfig
    from client_query_cache._shared.coordinator import Message


class ReaderFailure(TypedDict):
    endpoint: AsyncEndpoint
    reader: asyncio.StreamReader
    writer: Mock
    pending: asyncio.Future[Message]


@pytest.fixture
def closed_connection(frame_prefix: bytes) -> Iterator[_SyncConnection]:
    receiver, peer = socket.socketpair()
    with receiver, peer:
        peer.sendall(frame_prefix)
        peer.shutdown(socket.SHUT_WR)
        yield _SyncConnection(receiver)


@pytest.mark.parametrize(
    "frame_prefix",
    [b"", _REPLY_FRAME[: LENGTH_BYTES - 1], _REPLY_FRAME[:-1]],
    ids=["before-frame", "partial-header", "partial-body"],
)
def test_sync_receive_rejects_eof_before_a_complete_reply(
    closed_connection: _SyncConnection, frame_prefix: bytes
) -> None:
    counters = EndpointCounters()

    with pytest.raises(ConnectionResetError, match="owner closed the attachment"):
        closed_connection.receive(
            time.monotonic() + _RECEIVE_TIMEOUT_SECONDS, len(_REPLY_FRAME), counters
        )

    assert counters.bytes_received == len(frame_prefix)
    assert closed_connection.inbox == frame_prefix


@pytest.fixture(params=[False, True], ids=["disabled", "enabled"])
def endpoint(tmp_path: Path, request: pytest.FixtureRequest) -> AsyncEndpoint:
    registration = Registration.load(
        Path("development/benchmarks/stream_cost/shared_cache/fixtures/v6/config.json")
    )
    config = owner_config(
        registration,
        "mongodb://localhost",
        str(tmp_path),
        b"test-capability",
        "shared-index",
    )
    return AsyncEndpoint(
        replace(attachment_for(config), enable_telemetry=request.param)
    )


@pytest.fixture
async def reader_failure(endpoint: AsyncEndpoint) -> AsyncGenerator[ReaderFailure]:
    writer = Mock(spec=asyncio.StreamWriter)
    reader = asyncio.StreamReader()
    pending: asyncio.Future[Message] = asyncio.get_running_loop().create_future()
    endpoint._writer = writer
    endpoint._pending[1] = (writer, pending)
    yield {
        "endpoint": endpoint,
        "reader": reader,
        "writer": writer,
        "pending": pending,
    }
    await endpoint.close()


@pytest.fixture(params=["sync", "async"])
async def closed_endpoint(
    endpoint: AsyncEndpoint, request: pytest.FixtureRequest
) -> SyncEndpoint | AsyncEndpoint:
    if request.param == "sync":
        synchronous = SyncEndpoint(endpoint.config, require_owner=False)
        synchronous.close()
        return synchronous
    await endpoint.close()
    return endpoint


def test_closed_endpoints_discard_one_way_messages(
    closed_endpoint: SyncEndpoint | AsyncEndpoint,
) -> None:
    closed_endpoint.send({"op": "discard", "handle": b"expired"})
    assert not closed_endpoint.connected
    if closed_endpoint.config.enable_telemetry:
        assert closed_endpoint.counters.dropped_one_way == 1


def test_sync_close_rejects_a_connection_finishing_its_handshake(
    endpoint: AsyncEndpoint, monkeypatch: pytest.MonkeyPatch
) -> None:
    synchronous = SyncEndpoint(endpoint.config, require_owner=False)
    opened: list[socket.socket] = []

    def handshake(
        endpoint_in_use: SyncEndpoint, connection: _SyncConnection, _deadline: float
    ) -> Message:
        opened.append(connection.sock)
        endpoint_in_use.close()
        return {"r": "ok", "incarnation": 1}

    monkeypatch.setattr(SyncEndpoint, "_handshake", handshake)
    monkeypatch.setattr(synchronous, "_retry_after", 0.0)

    assert synchronous.request({"op": "metadata"}) is None

    (sock,) = opened
    assert sock.fileno() == -1
    assert synchronous.incarnation is None
    assert not synchronous._connections


@pytest.mark.parametrize(
    "error_type",
    [BrokenPipeError, ConnectionResetError],
    ids=["broken-pipe", "connection-reset"],
)
async def test_reader_transport_failure_abandons_pending_requests(
    reader_failure: ReaderFailure,
    error_type: type[ConnectionError],
) -> None:
    endpoint = reader_failure["endpoint"]
    reader_failure["reader"].set_exception(error_type("peer closed the connection"))

    await endpoint._read_loop(reader_failure["reader"], reader_failure["writer"])

    assert endpoint._writer is None
    assert reader_failure["pending"].result() == {"r": "lost"}
    assert endpoint._pending == {}
    reader_failure["writer"].close.assert_called_once()


@pytest.mark.parametrize(
    "error",
    [OSError(errno.ENOTCONN, "transport is not connected"), ConnectionResetError()],
    ids=["not-connected", "reset"],
)
async def test_reconnect_handshake_transport_failure_bypasses_cache(
    endpoint: AsyncEndpoint, monkeypatch: pytest.MonkeyPatch, error: OSError
) -> None:
    reader = asyncio.StreamReader()
    reader.set_exception(error)
    writer = Mock(spec=asyncio.StreamWriter)
    monkeypatch.setattr(
        asyncio, "open_unix_connection", AsyncMock(return_value=(reader, writer))
    )
    assert await endpoint.request({"op": "metadata"}) is None
    if endpoint.config.enable_telemetry:
        assert endpoint.counters.failures == 1
    assert endpoint._writer is None
    assert endpoint._pending == {}
    writer.close.assert_called_once()


async def test_handshake_timeout_reuses_unreachable_owner_backoff(
    endpoint: AsyncEndpoint, monkeypatch: pytest.MonkeyPatch
) -> None:
    writer = Mock(spec=asyncio.StreamWriter)
    connect = AsyncMock(return_value=(asyncio.StreamReader(), writer))
    monkeypatch.setattr(asyncio, "open_unix_connection", connect)

    assert await endpoint.request({"op": "metadata"}) is None
    assert await endpoint.request({"op": "metadata"}) is None
    if endpoint.config.enable_telemetry:
        assert endpoint.counters.timeouts == 1
    assert endpoint._writer is None
    assert endpoint._pending == {}
    connect.assert_awaited_once()
    writer.close.assert_called_once()


@pytest.fixture
def incompatible_peer(
    endpoint: AsyncEndpoint, socket_directory: Path
) -> Iterator[AttachmentConfig]:
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    path = socket_directory / "incompatible.sock"
    listener.bind(str(path))
    listener.listen(1)
    listener.settimeout(5)

    def respond() -> None:
        peer, _address = listener.accept()
        with peer:
            peer.recv(65_536)
            peer.sendall(encode_frame({"v": PROTOCOL_VERSION + 1, "id": 0, "r": "ok"}))

    thread = threading.Thread(target=respond, daemon=True)
    thread.start()
    yield replace(
        endpoint.config,
        socket_path=str(path),  # pytriage: TR6 - socket_path is a str.
    )
    listener.close()
    thread.join(5)
    assert not thread.is_alive()


@pytest.mark.parametrize("asynchronous", [False, True])
async def test_incompatible_handshake_is_a_hard_error(
    incompatible_peer: AttachmentConfig, asynchronous: bool
) -> None:
    if asynchronous:
        with pytest.raises(ProtocolError, match="version"):
            await AsyncEndpoint.attach(incompatible_peer, require_owner=False)
    else:
        with pytest.raises(ProtocolError, match="version"):
            SyncEndpoint(incompatible_peer, require_owner=False)


def test_admission_recovery_expires_without_changing_diagnostic_counters(
    endpoint: AsyncEndpoint, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Advance across the endpoint's 100 ms recovery window.
    clock = Mock(side_effect=(1.0, 1.05, 1.11))
    monkeypatch.setattr(attachment, "time", Mock(monotonic=clock))
    recovery = endpoint.admission_recovery
    recovery.dropped()
    active_before_enqueue = recovery.active
    assert not active_before_enqueue
    assert recovery.enqueued(recovery.generation)
    assert not recovery.awaiting_capacity
    assert not recovery.enqueued(recovery.generation)
    active_after_enqueue = recovery.active
    assert active_after_enqueue
    active_after_expiry = recovery.active
    assert not active_after_expiry
    assert recovery.fallback_until == 0
    assert not recovery.active
    assert clock.call_count == 3
    if endpoint.config.enable_telemetry:
        assert endpoint.counters.native_admission_recoveries == 0
    else:
        assert endpoint._counters is None


def test_enqueue_started_before_a_new_drop_cannot_reopen_recovery(
    endpoint: AsyncEndpoint,
) -> None:
    recovery = endpoint.admission_recovery
    recovery.dropped()
    in_flight_generation = recovery.generation
    recovery.dropped()

    assert not recovery.enqueued(in_flight_generation)
    assert recovery.awaiting_capacity
    assert recovery.fallback_until == 0
    assert recovery.enqueued(recovery.generation)
    assert not recovery.enqueued(in_flight_generation)


def test_native_enqueue_updates_recovery_independently_of_counters(
    endpoint: AsyncEndpoint,
) -> None:
    recovery = endpoint.admission_recovery
    recovery.dropped()
    reader = Mock(spec=ReaderIndex)
    reader.enqueue_admission.return_value = True
    message: Message = {
        "op": "admit-local",
        "ns": ["db", "catalogue"],
        "slot": [0, 0],
        "epoch": 0,
        "incarnation": 1,
        "token": [0, 0, time.monotonic_ns()],
        "identity": encode_key(1),
        "shape": encode_key("full"),
        "value": encode_value({"_id": 1}),
    }
    assert (
        attachment._one_way_frame(
            message, endpoint.config, endpoint._counters, reader, recovery
        )
        is None
    )
    assert not recovery.awaiting_capacity
    assert recovery.fallback_until > 0
    if endpoint.config.enable_telemetry:
        assert endpoint.counters.native_admission_recoveries == 1
    else:
        assert endpoint._counters is None


@pytest.fixture
async def blocked_endpoint(endpoint: AsyncEndpoint) -> AsyncGenerator[AsyncEndpoint]:
    sender, peer = socket.socketpair()
    sender.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
    endpoint.config = replace(endpoint.config, frame_limit=512 * 1024)
    _stream, writer = await asyncio.open_unix_connection(sock=sender)
    endpoint._writer = writer
    with peer:
        try:
            yield endpoint
        finally:
            writer.transport.abort()
            await endpoint.close()
            await writer.wait_closed()


@pytest.mark.parametrize(
    "native_overflow", [False, True], ids=["socket", "native-full"]
)
async def test_async_admissions_bound_socket_buffer(
    blocked_endpoint: AsyncEndpoint, native_overflow: bool
) -> None:
    reader = Mock(spec=ReaderIndex) if native_overflow else None
    if reader is not None:
        reader.admissions_enabled = True
        reader.enqueue_admission.return_value = False
    message: Message = {"op": "admit", "payload": b"x" * (256 * 1024)}
    writer = blocked_endpoint._writer
    assert writer is not None

    for _ in range(128):
        blocked_endpoint.send(message.copy(), reader)
    await asyncio.sleep(0)

    assert (
        0
        < writer.transport.get_write_buffer_size()
        <= (blocked_endpoint.config.frame_limit + LENGTH_BYTES)
    )
    if blocked_endpoint.config.enable_telemetry:
        assert blocked_endpoint.counters.dropped_one_way > 0
        assert blocked_endpoint.counters.native_admission_drops == (
            blocked_endpoint.counters.dropped_one_way if native_overflow else 0
        )
    else:
        assert blocked_endpoint._counters is None
    assert blocked_endpoint.admission_recovery.awaiting_capacity is native_overflow


@pytest.fixture
async def buffered_local_index() -> AsyncGenerator[attachment.AsyncLocalIndex]:
    sender, peer = socket.socketpair()
    sender.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
    stream, writer = await asyncio.open_unix_connection(sock=sender)

    local = attachment.AsyncLocalIndex(Mock(spec=ReaderIndex), stream, writer, sender)
    writer.write(bytes(262_144))
    with peer:
        try:
            yield local
        finally:
            writer.transport.abort()
            await asyncio.sleep(0)
            try:
                await local.close()
            except asyncio.CancelledError:
                pass


async def test_cancelled_async_close_retains_registration_while_socket_is_open(
    buffered_local_index: attachment.AsyncLocalIndex,
) -> None:
    local = buffered_local_index
    assert local._writer.transport.get_write_buffer_size() > 0
    closing = asyncio.create_task(local.close())
    with pytest.raises(asyncio.CancelledError):
        await local._watcher
    await asyncio.sleep(0)
    assert not closing.done()
    assert local.descriptor >= 0

    closing.cancel()
    with pytest.raises(asyncio.CancelledError):
        await closing

    assert local.descriptor >= 0
    assert local in attachment._LOCAL_INDEXES
