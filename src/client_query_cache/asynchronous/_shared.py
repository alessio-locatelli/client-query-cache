from __future__ import annotations

import asyncio
import time
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self

from client_query_cache._core.async_cleanup import join_cleanup
from client_query_cache._core.collection_metadata import (
    SYSTEM_COLLECTION_PREFIX,
    CollectionMetadata,
)
from client_query_cache._core.errors import CacheClosedError, require_telemetry
from client_query_cache._core.namespace_metadata import NamespaceMetadataCache
from client_query_cache._core.selective_invalidation import database_policies
from client_query_cache._core.snapshots import BypassReason
from client_query_cache._shared.adapters import (
    KEY_CACHE_ENTRIES,
    NEGATIVE_METADATA_TTL_SECONDS,
    OWNER_UNAVAILABLE,
    PROTOTYPE_SCOPE,
    REATTACH_SECONDS,
    STALE_METADATA,
    LocalObservation,
    cached_metadata,
    metadata_from_reply,
    metadata_probe_token,
    reattached,
    remember_slot,
)
from client_query_cache._shared.adapters import (
    AsyncSharedCachedCollection as _SharedCachedCollection,
)
from client_query_cache._shared.attachment import (
    AsyncEndpoint,
    AsyncLocalIndex,
    attachment_unavailable,
)
from client_query_cache._shared.diagnostics import owner_snapshot_from_wire
from client_query_cache._shared.wire import KeyCache
from client_query_cache._types import NonNegativeInt
from client_query_cache.asynchronous._database import DatabaseView

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from pymongo import AsyncMongoClient
    from pymongo.asynchronous.collection import AsyncCollection

    from client_query_cache._core.collection_metadata import CollectionProbeResult
    from client_query_cache._core.keys import NamespaceId
    from client_query_cache._server import SharedCacheConnection
    from client_query_cache._shared.diagnostics import (
        SharedCacheStatistics,
        SharedOwnerSnapshot,
    )


class SharedCachedCollection[DocumentType: Mapping[str, Any]](
    _SharedCachedCollection[DocumentType, "SharedCachedDatabase[DocumentType]"]
):
    __slots__ = ()


class SharedCacheManager[DocumentType: Mapping[str, Any]]:
    """Use an async context or await ``attach`` before reading."""

    __slots__ = (
        "_attached",
        "_cleanup",
        "_client",
        "_closed",
        "_endpoint",
        "_keys",
        "_local",
        "_loop",
        "_max_entry_bytes",
        "_metadata",
        "_observation",
        "_policies",
        "_reattach",
        "_reattach_after",
        "_reattaching",
        "_slots",
    )

    def __init__(
        self, client: AsyncMongoClient[DocumentType], connection: SharedCacheConnection
    ) -> None:
        config = connection._attachment
        self._client = client
        self._closed = False
        self._endpoint = AsyncEndpoint(config)
        self._local: AsyncLocalIndex | None = None
        self._max_entry_bytes = config.max_entry_bytes
        self._observation = LocalObservation() if config.enable_telemetry else None
        self._keys = KeyCache(KEY_CACHE_ENTRIES)
        self._policies = database_policies(config.invalidation) or None
        self._metadata = NamespaceMetadataCache[CollectionMetadata](
            config.max_namespaces
        )
        self._slots = NamespaceMetadataCache[
            tuple[NonNegativeInt, NonNegativeInt, object]
        ](config.max_namespaces)
        self._reattach = False
        self._reattach_after = 0.0
        self._reattaching = asyncio.Lock()
        self._attached = False
        self._cleanup: asyncio.Task[None] | None = None
        self._loop = asyncio.get_running_loop()

    @classmethod
    async def attach(
        cls, client: AsyncMongoClient[DocumentType], connection: SharedCacheConnection
    ) -> Self:
        return await cls(client, connection).__aenter__()

    def _check_unclosed(self) -> None:
        self._endpoint._check_owner()
        if self._closed:
            raise CacheClosedError("the shared cache manager is closed")

    def _check_open(self) -> None:
        self._check_unclosed()
        self._check_loop()
        if not self._attached:
            raise CacheClosedError(
                "enter the async context or await attach before reading"
            )

    def _check_loop(self) -> None:
        if asyncio.get_running_loop() is not self._loop:
            raise CacheClosedError("shared manager belongs to another event loop")

    @property
    def enable_telemetry(self) -> bool:
        return self._endpoint.config.enable_telemetry

    def snapshot(self) -> SharedCacheStatistics:
        require_telemetry(enabled=self.enable_telemetry)
        assert self._observation is not None
        return self._observation.snapshot()

    async def owner_snapshot(self) -> SharedOwnerSnapshot | None:
        require_telemetry(enabled=self.enable_telemetry)
        self._check_open()
        reply = await self._endpoint.request({"op": "observe"})
        return None if reply is None else owner_snapshot_from_wire(reply)

    @property
    def client(self) -> AsyncMongoClient[DocumentType]:
        return self._client

    async def _reattach_local(self, local: AsyncLocalIndex | None) -> None:
        if self._reattaching.locked():
            return
        async with self._reattaching:
            if self._local is not local:
                return
            try:
                replacement = await AsyncLocalIndex.attach(self._endpoint.config)
            except OSError as error:
                if not attachment_unavailable(error):
                    raise
                self._reattach_after = time.monotonic() + REATTACH_SECONDS
                return
            self._local = replacement
            reattached(self)
        if local is not None:
            await local.close()

    async def _cache_ineligibility_reason(
        self,
        namespace: NamespaceId,
        probe: Callable[[], Awaitable[CollectionProbeResult | None]],
    ) -> BypassReason | str | None:
        if (
            self._reattach
            and (self._local is not None or self._endpoint.connected)
            and time.monotonic() >= self._reattach_after
        ):
            await self._reattach_local(self._local)
        cached = cached_metadata(self._metadata, namespace)
        if cached is not None and cached is not STALE_METADATA:
            return cached.bypass_reason or (
                PROTOTYPE_SCOPE if cached.default_collation is not None else None
            )
        if namespace.collection.startswith(SYSTEM_COLLECTION_PREFIX):
            return BypassReason.SYSTEM_COLLECTION
        metadata_version = self._metadata.version
        capacity = await self._endpoint.request(
            {
                "op": "metadata-probe",
                "ns": [namespace.database, namespace.collection],
            }
        )
        if capacity is None:
            return OWNER_UNAVAILABLE
        if capacity["r"] == "bypass":
            if capacity["reason"] == "namespace_capacity":
                self._metadata.put_if_version(
                    namespace,
                    CollectionMetadata(
                        checked_epoch=0,
                        bypass_reason=BypassReason.NAMESPACE_CAPACITY,
                        default_collation=None,
                        epoch_bound=False,
                        expires_at=(time.monotonic() + NEGATIVE_METADATA_TTL_SECONDS),
                    ),
                    metadata_version,
                )
            return str(capacity["reason"])
        assert capacity["r"] == "probe"
        probe_token = metadata_probe_token(capacity)
        metadata_requested = False
        try:
            probe_result = await probe()
            if probe_result is None:
                return BypassReason.METADATA_UNAVAILABLE
            probe_reason = probe_result.bypass_reason
            if probe_reason is BypassReason.MISSING_COLLECTION:
                return probe_reason
            if probe_reason is not None:
                self._metadata.put_if_version(
                    namespace,
                    CollectionMetadata(
                        checked_epoch=0,
                        bypass_reason=probe_reason,
                        default_collation=probe_result.default_collation,
                        epoch_bound=False,
                        expires_at=(time.monotonic() + NEGATIVE_METADATA_TTL_SECONDS),
                    ),
                    metadata_version,
                )
                return probe_reason
            metadata_requested = True
            reply = await self._endpoint.request(
                {
                    "op": "metadata",
                    "ns": [namespace.database, namespace.collection],
                    "probe_token": probe_token,
                }
            )
            metadata = metadata_from_reply(reply, probe_result)
            if not isinstance(metadata, CollectionMetadata):
                return metadata
            assert reply is not None
            remember_slot(self, namespace, reply)
            self._metadata.store(namespace, metadata)
            return metadata.bypass_reason or (
                PROTOTYPE_SCOPE if metadata.default_collation is not None else None
            )
        finally:
            if not metadata_requested:
                await self._endpoint.request(
                    {
                        "op": "metadata-cancel",
                        "ns": [namespace.database, namespace.collection],
                        "probe_token": probe_token,
                    }
                )

    def _default_collation_for(
        self, namespace: NamespaceId
    ) -> Mapping[str, Any] | None:
        metadata = cached_metadata(self._metadata, namespace)
        return None if metadata is None else metadata.default_collation

    def __getitem__(self, name: str) -> SharedCachedDatabase[DocumentType]:
        self._check_open()
        return SharedCachedDatabase(self, self._client[name])

    def get_cached_collection(
        self, collection: AsyncCollection[DocumentType]
    ) -> SharedCachedCollection[DocumentType]:
        self._check_open()
        if collection.database.client is not self._client:
            raise ValueError("collection belongs to a different client")
        return SharedCachedCollection(
            SharedCachedDatabase(self, collection.database), collection
        )

    async def __aenter__(self) -> Self:
        self._check_loop()
        self._check_unclosed()
        if not self._attached:
            try:  # noqa: PLW0717 - Close every partial attachment on failure or cancellation.
                self._endpoint = await AsyncEndpoint.attach(self._endpoint.config)
                try:
                    if self._endpoint.connected:
                        self._local = await AsyncLocalIndex.attach(
                            self._endpoint.config
                        )
                except OSError as error:
                    if not attachment_unavailable(error):
                        raise
                self._reattach = self._local is None
            except BaseException:
                await self.close()
                raise
            self._attached = True
        return self

    async def close(self) -> None:
        self._check_loop()
        self._endpoint._check_owner()
        if self._cleanup is None:
            self._closed = True
            self._cleanup = asyncio.create_task(self._release())
        await join_cleanup(self._cleanup)

    async def _release(self) -> None:
        if self._local is not None:
            await self._local.close()
        await self._endpoint.close()

    async def __aexit__(self, *_exc: object) -> None:
        await self.close()


class SharedCachedDatabase[DocumentType: Mapping[str, Any]](
    DatabaseView[DocumentType, SharedCacheManager[DocumentType]]
):
    __slots__ = ()

    def __getitem__(self, name: str) -> SharedCachedCollection[DocumentType]:
        self._manager._check_open()
        return SharedCachedCollection(self, self._database[name])
