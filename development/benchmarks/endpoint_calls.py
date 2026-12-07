from __future__ import annotations

from typing import TYPE_CHECKING, cast

from client_query_cache._shared.attachment import AsyncEndpoint, SyncEndpoint

if TYPE_CHECKING:
    from client_query_cache._shared.attachment import Message
    from client_query_cache._shared_index import ReaderIndex
    from client_query_cache._types import NonNegativeInt


class _CountedQueue:
    __slots__ = ("_calls", "_reader")

    def __init__(self, reader: ReaderIndex, calls: EndpointCalls) -> None:
        self._reader = reader
        self._calls = calls

    def enqueue_admission(self, frame: bytes) -> bool:
        queued = self._reader.enqueue_admission(frame)
        if queued:
            self._calls.native_admissions += 1
        return queued


class EndpointCalls:
    __slots__ = ("native_admissions", "one_way", "requests")

    def __init__(self) -> None:
        self.requests: NonNegativeInt = 0
        self.one_way: NonNegativeInt = 0
        self.native_admissions: NonNegativeInt = 0

    def install(self) -> None:
        sync_request = SyncEndpoint.request
        sync_send = SyncEndpoint.send
        async_request = AsyncEndpoint.request
        async_send = AsyncEndpoint.send

        def counted(reader: ReaderIndex | None) -> ReaderIndex | None:
            if reader is None:
                return None
            return cast("ReaderIndex", _CountedQueue(reader, self))

        def counted_sync_request(
            endpoint: SyncEndpoint, message: Message
        ) -> Message | None:
            self.requests += 1
            return sync_request(endpoint, message)

        async def counted_async_request(
            endpoint: AsyncEndpoint, message: Message
        ) -> Message | None:
            self.requests += 1
            return await async_request(endpoint, message)

        def counted_sync_send(
            endpoint: SyncEndpoint, message: Message, reader: ReaderIndex | None = None
        ) -> None:
            self.one_way += 1
            sync_send(endpoint, message, counted(reader))

        def counted_async_send(
            endpoint: AsyncEndpoint,
            message: Message,
            reader: ReaderIndex | None = None,
        ) -> None:
            self.one_way += 1
            async_send(endpoint, message, counted(reader))

        SyncEndpoint.request = counted_sync_request  # type: ignore[method-assign,assignment]
        SyncEndpoint.send = counted_sync_send  # type: ignore[method-assign,assignment]
        AsyncEndpoint.request = counted_async_request  # type: ignore[method-assign,assignment]
        AsyncEndpoint.send = counted_async_send  # type: ignore[method-assign,assignment]

    def snapshot(self) -> dict[str, NonNegativeInt]:
        return {
            "requests": self.requests,
            "one_way": self.one_way,
            "native_admissions": self.native_admissions,
        }


ENDPOINT_CALLS = EndpointCalls()
