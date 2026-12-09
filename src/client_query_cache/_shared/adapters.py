from __future__ import annotations

import time
from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, override

from pymongo.collation import Collation

from client_query_cache._core.canonical import canonicalize
from client_query_cache._core.codec import decode_value, encode_value
from client_query_cache._core.collection_metadata import CollectionMetadata
from client_query_cache._core.count_reads import count_read_options
from client_query_cache._core.cursor_capture import CursorCapture
from client_query_cache._core.find_one_reads import (
    CollationInput,
    find_one_options_cacheable,
    normalize_find_one_filter,
)
from client_query_cache._core.find_reads import FindReadShape, find_read_shape
from client_query_cache._core.identity_reads import (
    NO_IDENTITY,
    extract_id_anchor,
    normalize_identity_for_cache_key,
)
from client_query_cache._core.order_sensitive_keys import (
    canonical_order_sensitive_key,
    order_sensitive_discriminator_key,
)
from client_query_cache._core.read_classification import (
    _prepare_key,
    aggregate_has_unsupported_options,
    prepare_pipeline_key,
    prepare_query_key,
)
from client_query_cache._core.selective_invalidation import (
    collection_policy,
    read_proofs,
)
from client_query_cache._core.snapshots import BypassReason
from client_query_cache._shared.diagnostics import (
    REASONS_BY_VALUE,
    SharedBypassReason,
    SharedCacheStatistics,
    reason_counts,
)
from client_query_cache._shared.wire import (
    ProtocolError,
    UnportableKeyError,
)
from client_query_cache._types import NonNegativeInt, PositiveFloat
from client_query_cache.asynchronous import _collection as async_collection
from client_query_cache.asynchronous import _cursors as async_cursors
from client_query_cache.synchronous import _collection as sync_collection
from client_query_cache.synchronous import _cursors as sync_cursors

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from bson.codec_options import CodecOptions
    from pymongo.asynchronous.client_session import AsyncClientSession
    from pymongo.asynchronous.collection import AsyncCollection
    from pymongo.asynchronous.command_cursor import AsyncCommandCursor
    from pymongo.client_session import ClientSession
    from pymongo.synchronous.collection import Collection
    from pymongo.synchronous.command_cursor import CommandCursor

    from client_query_cache._core.canonical import Canonical
    from client_query_cache._core.collection_metadata import CollectionProbeResult
    from client_query_cache._core.find_reads import FindSource
    from client_query_cache._core.keys import NamespaceId
    from client_query_cache._core.namespace_metadata import NamespaceMetadataCache
    from client_query_cache._core.selective_invalidation import SelectiveInvalidation
    from client_query_cache._shared.attachment import (
        Message,
    )
    from client_query_cache._shared_index import ReaderIndex
    from client_query_cache.asynchronous._shared import (
        SharedCachedDatabase as AsyncSharedCachedDatabase,
    )
    from client_query_cache.asynchronous._shared import (
        SharedCacheManager as AsyncSharedCacheManager,
    )
    from client_query_cache.synchronous._shared import (
        SharedCachedDatabase,
        SharedCacheManager,
    )

    type Shared = SharedCacheManager[Any] | AsyncSharedCacheManager[Any]
    type Cursor = SharedCachedCursor[Any] | AsyncSharedCachedCursor[Any]
    type View = SharedCachedCollection[Any, Any] | AsyncSharedCachedCollection[Any, Any]
    type CountProofInput = tuple[Mapping[str, Any], object, bool]

STALE_METADATA = CollectionMetadata(
    checked_epoch=0, bypass_reason=None, default_collation=None
)
UNPORTABLE_KEY = SharedBypassReason.UNPORTABLE_KEY
PROTOTYPE_SCOPE = SharedBypassReason.SHARED_SCOPE
METADATA_REFRESH = SharedBypassReason.METADATA_REFRESH
OWNER_UNAVAILABLE = SharedBypassReason.OWNER_UNAVAILABLE
NO_LOCAL_HIT = object()
KEY_CACHE_ENTRIES = 8192
REATTACH_SECONDS = 0.1
NEGATIVE_METADATA_TTL_SECONDS: PositiveFloat = 1.0


@dataclass(slots=True)
class LocalObservation:
    hits: NonNegativeInt = 0
    misses: NonNegativeInt = 0
    oversized: NonNegativeInt = 0
    bypasses: dict[SharedBypassReason, NonNegativeInt] = field(default_factory=dict)

    def record_bypass(self, reason: str) -> None:
        try:
            member = REASONS_BY_VALUE[reason]
        except KeyError:
            member = SharedBypassReason.UNSPECIFIED
        try:
            self.bypasses[member] += 1
        except KeyError:
            self.bypasses[member] = 1

    def record_oversized_bypass(self) -> None:
        self.oversized += 1

    def snapshot(self) -> SharedCacheStatistics:
        recorded = self.bypasses.copy()
        return SharedCacheStatistics(
            self.hits,
            self.misses,
            sum(recorded.values()),
            self.oversized,
            reason_counts(recorded),
        )


class _RemoteCaptureCore:
    __slots__ = ("_send", "max_entry_bytes", "observation")

    def __init__(
        self,
        send: Callable[[Message], None],
        max_entry_bytes: NonNegativeInt,
        observation: LocalObservation | None,
    ) -> None:
        self._send = send
        self.max_entry_bytes = max_entry_bytes
        self.observation = observation

    @property
    def enable_telemetry(self) -> bool:
        return self.observation is not None

    def record_oversized_bypass(self) -> None:
        assert self.observation is not None
        self.observation.record_oversized_bypass()

    def discard(self, handle: object) -> None:
        self._send({"op": "discard", "handle": handle})

    def admit_namespace_encoded(
        self,
        capture: object,
        _discriminator: object,
        encoded: bytes,
        *,
        find_source: FindSource | None,  # noqa: ARG002 - The owner derives it.
    ) -> None:
        admission = _encoded_admission(
            capture, encoded, self.max_entry_bytes, self.observation
        )
        assert admission is not None
        self._send(admission)


class RemoteCursorCapture(CursorCapture):
    __slots__ = ("_remote",)

    def __init__(
        self,
        remote: _RemoteCaptureCore,
        handle: object,
        discriminator: object,
        codec_options: CodecOptions[Any],
        *,
        find_source: FindSource | None,
    ) -> None:
        super().__init__(
            remote,  # type: ignore[arg-type]
            handle,  # type: ignore[arg-type]
            discriminator,
            codec_options,
            find_source=find_source,
        )
        self._remote = remote

    @override
    def abandon(self) -> None:
        if self._active:
            self._remote.discard(self._capture)
        super().abandon()


@dataclass(frozen=True, slots=True)
class LocalMiss:
    message: Message
    reader: ReaderIndex
    recover_socket: bool


def _admission(
    handle: object,
    value: object,
    codec_options: CodecOptions[Any],
    max_entry_bytes: NonNegativeInt,
    observation: LocalObservation | None,
) -> Message | None:
    return _encoded_admission(
        handle, encode_value(value, codec_options), max_entry_bytes, observation
    )


def _encoded_admission(
    handle: object,
    encoded: bytes,
    max_entry_bytes: NonNegativeInt,
    observation: LocalObservation | None,
) -> Message | None:
    if len(encoded) > max_entry_bytes:
        if observation is not None:
            observation.record_oversized_bypass()
        if isinstance(handle, LocalMiss):
            return None
        return {"op": "discard", "handle": handle}
    if isinstance(handle, LocalMiss):
        return {**handle.message, "value": encoded}
    return {"op": "admit", "handle": handle, "value": encoded}


def metadata_from_reply(
    reply: Message | None, probe_result: CollectionProbeResult | None
) -> CollectionMetadata | BypassReason | str:
    if reply is None:
        return OWNER_UNAVAILABLE
    if reply["r"] != "ok":
        return str(reply["reason"])
    if probe_result is None:
        return BypassReason.METADATA_UNAVAILABLE
    if probe_result.bypass_reason in {
        BypassReason.MISSING_COLLECTION,
        BypassReason.METADATA_UNAVAILABLE,
    }:
        return probe_result.bypass_reason
    epoch = reply["epoch"]
    assert isinstance(epoch, int)
    return CollectionMetadata(
        checked_epoch=epoch,
        bypass_reason=probe_result.bypass_reason,
        default_collation=probe_result.default_collation,
    )


def metadata_probe_token(reply: Message) -> NonNegativeInt:
    token = reply["probe_token"]
    if type(token) is not int or token < 0:
        raise ProtocolError("metadata probe token is invalid")
    return token


def cached_metadata(
    metadata_cache: NamespaceMetadataCache[CollectionMetadata], namespace: NamespaceId
) -> CollectionMetadata | None:
    metadata = metadata_cache.find(namespace)
    if (
        metadata is not None
        and metadata.expires_at is not None
        and metadata.expires_at <= time.monotonic()
    ):
        metadata_cache.remove(namespace)
        return None
    return metadata


def _select(
    shared: Shared, operation: str, namespace: NamespaceId, **fields: object
) -> Message | str:
    metadata = cached_metadata(shared._metadata, namespace)
    if metadata is None:
        return METADATA_REFRESH
    return {
        "op": operation,
        "ns": [namespace.database, namespace.collection],
        "epoch": metadata.checked_epoch,
        **fields,
    }


def _identity_keys(
    view: View, identity: object, read_shape: object
) -> tuple[bytes, bytes] | str:
    cache_identity = normalize_identity_for_cache_key(
        identity, view._collection.codec_options, view._shared.client.codec_options
    )
    default_shape = (
        view._default_shape_key if read_shape is view._find_one_default_shape else None
    )
    if isinstance(default_shape, str):
        return default_shape
    try:
        return (
            view._shared._keys.encode(canonical_order_sensitive_key(cache_identity)),
            default_shape
            if default_shape is not None
            else view._shared._keys.encode(read_shape),
        )
    except UnportableKeyError:
        return UNPORTABLE_KEY


def _default_shape_key(view: View) -> bytes | str:
    shape, reason = _prepare_key(view._find_one_default_shape)
    if reason is not None:
        return UNPORTABLE_KEY
    try:
        return view._shared._keys.encode(shape)
    except UnportableKeyError:
        return UNPORTABLE_KEY


def _identity_message(view: View, keys: tuple[bytes, bytes] | str) -> Message | str:
    if isinstance(keys, str):
        return keys
    identity_key, shape_key = keys
    return _select(
        view._shared,
        "select-identity",
        view._namespace(),
        identity=identity_key,
        shape=shape_key,
    )


def _local_select(view: View, keys: tuple[bytes, bytes] | str) -> object:
    shared = view._shared
    local = shared._local
    if local is None or isinstance(keys, str):
        return NO_LOCAL_HIT
    namespace = view._namespace()
    assignment = shared._slots.find(namespace)
    if assignment is None:
        return NO_LOCAL_HIT
    database, slot, incarnation = assignment
    if incarnation != local.incarnation:
        shared._reattach = True
        return NO_LOCAL_HIT
    metadata = cached_metadata(shared._metadata, namespace)
    if metadata is None:
        return NO_LOCAL_HIT
    identity_key, shape_key = keys
    payload = local.reader.lookup(
        database, slot, metadata.checked_epoch, identity_key, shape_key
    )
    if payload is None:
        if local.reader.detached:
            shared._reattach = True
            return NO_LOCAL_HIT
        if identity_key == b"":
            return NO_LOCAL_HIT
        token = local.reader.capture(database, slot, metadata.checked_epoch)
        if token is not None:
            return LocalMiss(
                {
                    "op": "admit-local",
                    "ns": [namespace.database, namespace.collection],
                    "slot": [database, slot],
                    "epoch": metadata.checked_epoch,
                    "incarnation": incarnation,
                    "identity": identity_key,
                    "shape": shape_key,
                    "token": token,
                },
                local.reader,
                recover_socket=(
                    shared._endpoint.admission_recovery.fallback_until > 0
                    and not shared._endpoint.connected
                    and shared._endpoint.admission_recovery.active
                ),
            )
        return NO_LOCAL_HIT
    if shared._observation is not None:
        shared._observation.hits += 1
    return decode_value(payload, view._collection.codec_options)


def remember_slot(shared: Shared, namespace: NamespaceId, reply: Message) -> None:
    slot = reply["slot"]
    assert isinstance(slot, list)
    shared._slots.store(namespace, (slot[0], slot[1], shared._endpoint.incarnation))


def reattached(shared: Shared) -> None:
    shared._reattach = False
    shared._slots.clear()
    shared._metadata.clear()


def _find_message(cursor: Cursor, shape: FindReadShape) -> Message | str | None:
    shared = cursor._shared
    local = shared._local
    try:
        if local is None:
            family = shared._keys.encode(canonicalize(shape.family))
        else:
            family, key = shared._keys.find(shape.family, shape.limit)
    except UnportableKeyError:
        return UNPORTABLE_KEY
    if local is not None:
        documents = _local_select(cursor._view, (b"", key))
        if documents is not NO_LOCAL_HIT:
            assert isinstance(documents, list)
            _apply_find_hit(cursor, documents, shape.limit)
            return None
    message = _select(
        shared,
        "select-find",
        cursor._view._namespace(),
        family=family,
        limit=shape.limit,
    )
    policy = cursor._view._selective_policy
    if (
        policy is not None
        and policy.insert_partition_field is not None
        and isinstance(message, dict)
    ):
        _add_proofs(
            message,
            policy,
            cursor._spec,
            cursor._collation,
            count=False,
            hinted=False,
        )
    return message


def _add_proofs(
    message: Message,
    policy: SelectiveInvalidation,
    filter_document: object,
    collation: object,
    *,
    count: bool,
    hinted: bool,
) -> None:
    partition, dependencies = read_proofs(
        policy, None, filter_document, collation=collation, count=count, hinted=hinted
    )
    if partition is not None:
        message["partition"] = partition
    if dependencies is not None:
        message["dependencies"] = dependencies


def _prepare_find_shape(
    cursor: Cursor, shape: FindReadShape
) -> tuple[FindReadShape, BypassReason | str | None]:
    unsupported = (
        cursor._unsupported
        or cursor._query_flags
        or cursor._explain
        or any(
            option is not None
            for option in (
                cursor._hint,
                cursor._comment,
                cursor._max_time_ms,
                cursor._max_await_time_ms,
                cursor._max_scan,
                cursor._max,
                cursor._min,
                cursor._return_key,
                cursor._show_record_id,
                cursor._snapshot,
                cursor._allow_disk_use,
                cursor._let,
            )
        )
    )
    reason: BypassReason | str | None = cursor._view._request_bypass_reason(
        session=cursor._session,
        has_unsupported_options=bool(unsupported),
    )
    reason = reason or _shared_collation_reason(cursor._collation)
    if reason is not None:
        return shape, reason
    family, reason = prepare_query_key(cursor._spec, cursor._projection, shape.family)
    return FindReadShape(family, shape.limit), reason


def _shape(cursor: Cursor) -> FindReadShape:
    return find_read_shape(
        cursor._spec,
        cursor._projection,
        cursor._ordering,
        cursor._skip,
        cursor._limit,
        collation=cursor._collation,
        codec=cursor._view._codec_identity,
    )


def _outcome(shared: Shared, namespace: NamespaceId, reply: Message | None) -> str:
    if reply is None:
        if shared._observation is not None:
            shared._observation.record_bypass(OWNER_UNAVAILABLE)
        return "bypass"
    kind = str(reply["r"])
    if kind == "refresh":
        shared._metadata.store(namespace, STALE_METADATA)
        if shared._observation is not None:
            shared._observation.record_bypass(METADATA_REFRESH)
    elif kind == "bypass":
        if shared._observation is not None:
            shared._observation.record_bypass(str(reply["reason"]))
    elif kind == "hit":
        if shared._observation is not None:
            shared._observation.hits += 1
    elif shared._observation is not None:
        shared._observation.misses += 1
    return kind


def _apply_find_reply(
    cursor: Cursor, reply: Message | None, shape: FindReadShape
) -> None:
    shared = cursor._shared
    outcome = _outcome(shared, cursor._view._namespace(), reply)
    if outcome == "hit":
        assert reply is not None
        documents: list[Any] = decode_value(  # type: ignore[assignment]
            reply["value"],  # type: ignore[arg-type]
            cursor._codec_options,
        )
        _apply_find_hit(cursor, documents, shape.limit)
        return
    if outcome != "miss":
        return
    assert reply is not None
    if reply["handle"] is None:
        return
    cursor._capture = RemoteCursorCapture(
        _RemoteCaptureCore(
            shared._endpoint.send, shared._max_entry_bytes, shared._observation
        ),
        reply["handle"],
        None,
        cursor._codec_options,
        find_source=None,
    )
    forced = cursor._view._forced_collection_handle()
    cursor._read_concern = forced.read_concern
    cursor._read_preference = forced.read_preference


def _apply_find_hit(cursor: Cursor, documents: list[Any], limit: int) -> None:
    if limit > 0 and len(documents) > limit:
        documents = documents[:limit]
    cursor._data = deque(documents)
    cursor._retrieved = len(documents)
    cursor._id = 0
    cursor._killed = True


def _identity_outcome(
    view: View,
    message: Message | str,
    reply: Message | None,
    native_miss: LocalMiss | None = None,
) -> tuple[str, object]:
    if isinstance(message, str):
        if view._shared._observation is not None:
            view._shared._observation.record_bypass(message)
        return "bypass", None
    if reply is None and native_miss is not None:
        if view._shared._observation is not None:
            view._shared._observation.misses += 1
        return "miss", native_miss
    outcome = _outcome(view._shared, view._namespace(), reply)
    if outcome == "hit":
        assert reply is not None
        return outcome, decode_value(
            reply["value"],  # type: ignore[arg-type]
            view._collection.codec_options,
        )
    if outcome == "miss":
        assert reply is not None
        return outcome, reply["handle"]
    return outcome, None


def _shared_collation_reason(collation: object) -> str | None:
    if collation is None or (
        collation.document if isinstance(collation, Collation) else collation
    ) == {"locale": "simple"}:
        return None
    return PROTOTYPE_SCOPE


def _namespace_message(view: View, discriminator: object) -> Message | str:
    try:
        key = view._shared._keys.encode(canonicalize(discriminator))
    except UnportableKeyError:
        return UNPORTABLE_KEY
    return _select(view._shared, "select-namespace", view._namespace(), shape=key)


def _namespace_local(view: View, message: Message | str) -> object:
    if isinstance(message, str):
        return NO_LOCAL_HIT
    return _local_select(view, (b"", message["shape"]))  # type: ignore[arg-type]


def _remote_capture(
    view: View, handle: object, discriminator: object
) -> RemoteCursorCapture:
    return RemoteCursorCapture(
        _RemoteCaptureCore(
            view._shared._endpoint.send,
            view._shared._max_entry_bytes,
            view._shared._observation,
        ),
        handle,
        discriminator,
        view.raw.codec_options,
        find_source=None,
    )


def _scalar_key(
    view: View,
    method: str,
    filter_query: Mapping[str, Any] | None,
    projection: Mapping[str, Any] | Sequence[str] | None,
    collation: object,
    *,
    options: object,
    reason: BypassReason | str | None = None,
) -> tuple[object, BypassReason | str | None]:
    reason = reason or _shared_collation_reason(collation)
    if reason is not None:
        return None, reason
    discriminator = order_sensitive_discriminator_key(
        (
            method,
            filter_query,
            projection,
            (collation.document if isinstance(collation, Collation) else collation),
            options,
            view._codec_identity,
        )
    )
    discriminator, reason = prepare_query_key(filter_query, projection, discriminator)
    return discriminator, reason


def _count_key(
    view: View,
    filter_query: Mapping[str, Any],
    options: tuple[object, object, object, object],
    *,
    reason: BypassReason | str | None = None,
) -> tuple[object, BypassReason | str | None]:
    reason = reason or _shared_collation_reason(options[2])
    if reason is not None:
        return None, reason
    discriminator = order_sensitive_discriminator_key(
        (
            "count_documents",
            filter_query,
            *options,
            view._codec_identity,
        )
    )
    discriminator, reason = prepare_query_key(filter_query, None, discriminator)
    return discriminator, reason


def _publish_scalar(view: View, handle: object, value: object) -> None:
    if handle is None:
        return
    admission = _admission(
        handle,
        value,
        view.raw.codec_options,
        view._shared._max_entry_bytes,
        view._shared._observation,
    )
    assert admission is not None
    view._shared._endpoint.send(admission)


def _default_identity_request(
    view: View,
    filter_query: object,
    projection: object,
    collation: CollationInput | None,
    kwargs: Mapping[str, object],
) -> tuple[Mapping[str, Any], int, Canonical, BypassReason | None] | None:
    if (
        projection is not None
        or collation is not None
        or kwargs
        or type(filter_query) is not dict
        or len(filter_query) != 1
    ):
        return None
    if type(next(iter(filter_query))) is not str:
        return None
    try:
        identity = filter_query["_id"]
    except KeyError:
        return None
    if (
        type(identity) is not int
        or view._shared._default_collation_for(view._namespace()) is not None
    ):
        return None
    reason = view._request_bypass_reason(session=None, has_unsupported_options=False)
    if reason is not None:
        return filter_query, identity, None, reason
    shape, reason = _prepare_key(view._find_one_default_shape)
    return filter_query, identity, shape, reason


class SharedCachedCursor[DocumentType: Mapping[str, Any]](
    sync_cursors.CursorView[DocumentType, "SharedCachedCollection[DocumentType, Any]"]
):
    def __init__(
        self,
        view: SharedCachedCollection[DocumentType, Any],
        *args: object,
        **kwargs: object,
    ) -> None:
        self._shared: SharedCacheManager[Any] = view._shared
        super().__init__(view, *args, **kwargs)

    @override
    def _prepare(self) -> None:
        self._prepared = True
        shape, reason = _prepare_find_shape(self, _shape(self))
        if reason is None:
            reason = self._view._cache_ineligibility_reason()
        if reason is not None:
            if self._shared._observation is not None:
                self._shared._observation.record_bypass(reason)
            return
        message = _find_message(self, shape)
        if message is None:
            return
        if isinstance(message, str):
            if self._shared._observation is not None:
                self._shared._observation.record_bypass(message)
            return
        _apply_find_reply(self, self._shared._endpoint.request(message), shape)


class AsyncSharedCachedCursor[DocumentType: Mapping[str, Any]](
    async_cursors.CursorView[
        DocumentType, "AsyncSharedCachedCollection[DocumentType, Any]"
    ]
):
    def __init__(
        self,
        view: AsyncSharedCachedCollection[DocumentType, Any],
        *args: object,
        **kwargs: object,
    ) -> None:
        self._shared: AsyncSharedCacheManager[Any] = view._shared
        super().__init__(view, *args, **kwargs)

    @override
    async def _prepare(self) -> None:
        self._prepared = True
        shape, reason = _prepare_find_shape(self, _shape(self))
        if reason is None:
            reason = await self._view._cache_ineligibility_reason()
        if reason is not None:
            if self._shared._observation is not None:
                self._shared._observation.record_bypass(reason)
            return
        message = _find_message(self, shape)
        if message is None:
            return
        if isinstance(message, str):
            if self._shared._observation is not None:
                self._shared._observation.record_bypass(message)
            return
        _apply_find_reply(self, await self._shared._endpoint.request(message), shape)


class SharedCachedCollection[
    DocumentType: Mapping[str, Any],
    Parent: SharedCachedDatabase[Any],
](sync_collection.CollectionView[DocumentType, Parent]):
    __slots__ = ("_default_shape_key", "_selective_policy", "_shared")

    def __init__(
        self,
        database: Parent,
        collection: Collection[DocumentType],
    ) -> None:
        super().__init__(database, collection)
        self._shared: SharedCacheManager[DocumentType] = database.manager
        self._default_shape_key = _default_shape_key(self)
        self._selective_policy = collection_policy(
            self._shared._policies, self._namespace()
        )

    def _cache_ineligibility_reason(self) -> BypassReason | str | None:
        return self._shared._cache_ineligibility_reason(
            self._namespace(), self._probe_collection
        )

    def _read_namespace[Value](
        self,
        discriminator: object,
        reason: BypassReason | str | None,
        read: Callable[[Collection[DocumentType]], Value],
        count: CountProofInput | None = None,
    ) -> Value:
        self._shared._check_open()
        if reason is None:
            reason = self._cache_ineligibility_reason()
        if reason is not None:
            if self._shared._observation is not None:
                self._shared._observation.record_bypass(reason)
            return read(self.raw)
        message = _namespace_message(self, discriminator)
        snapshot = _namespace_local(self, message)
        if snapshot is not NO_LOCAL_HIT:
            return snapshot  # type: ignore[return-value]
        if count is not None and isinstance(message, dict):
            assert self._selective_policy is not None
            filter_document, collation, hinted = count
            _add_proofs(
                message,
                self._selective_policy,
                filter_document,
                collation,
                count=True,
                hinted=hinted,
            )
        reply = (
            self._shared._endpoint.request(message)
            if isinstance(message, dict)
            else None
        )
        outcome, handle = _identity_outcome(self, message, reply)
        if outcome == "hit":
            return handle  # type: ignore[return-value]
        if outcome != "miss":
            return read(self.raw)
        try:
            value = read(self._forced_collection_handle())
        except BaseException:
            if handle is not None:
                self._shared._endpoint.send({"op": "discard", "handle": handle})
            raise
        _publish_scalar(self, handle, value)
        return value

    def find_one(
        self,
        filter: object = None,
        projection: Mapping[str, Any] | Sequence[str] | None = None,
        *,
        collation: CollationInput | None = None,
        **kwargs: object,
    ) -> DocumentType | None:
        self._shared._check_open()
        prepared = _default_identity_request(
            self, filter, projection, collation, kwargs
        )
        if prepared is not None:
            filter_query, identity, shape, prepared_reason = prepared
            reason: BypassReason | str | None = prepared_reason
            if reason is None:
                reason = self._cache_ineligibility_reason()
            if reason is None:
                return self._find_one_by_id(
                    identity, filter_query, projection, shape, sort=None, collation=None
                )
            if self._shared._observation is not None:
                self._shared._observation.record_bypass(reason)
        else:
            anchor, _remainder = extract_id_anchor(filter)
            if (
                anchor is not NO_IDENTITY
                and _shared_collation_reason(collation) is None
            ):
                return self._find_one_anchored(filter, projection, collation, kwargs)
            return self._generic_find_one(filter, projection, collation, kwargs)
        return self.raw.find_one(filter, projection, collation=collation, **kwargs)

    def _find_one_anchored(
        self,
        filter_query: object,
        projection: Mapping[str, Any] | Sequence[str] | None,
        collation: CollationInput | None,
        kwargs: Mapping[str, Any],
    ) -> DocumentType | None:
        options = dict(kwargs)
        session = options.pop("session", None)
        sort = options.pop("sort", None)
        reason, query, _key, identity, _remainder, read_shape = self._classify_find_one(
            filter_query,
            projection,
            sort,
            collation,
            session=session,
            has_unsupported_options=bool(options),
        )
        bypass = reason if reason is not None else self._cache_ineligibility_reason()
        if bypass is None:
            return self._find_one_by_id(
                identity, query, projection, read_shape, sort=sort, collation=collation
            )
        if self._shared._observation is not None:
            self._shared._observation.record_bypass(bypass)
        return self.raw.find_one(
            filter_query, projection, collation=collation, **kwargs
        )

    def _generic_find_one(
        self,
        filter_query: object,
        projection: Mapping[str, Any] | Sequence[str] | None,
        collation: CollationInput | None,
        kwargs: Mapping[str, Any],
    ) -> DocumentType | None:
        options = dict(kwargs)
        session = options.pop("session", None)
        sort = options.pop("sort", None)
        filter_query = normalize_find_one_filter(filter_query)
        reason = self._request_bypass_reason(
            session=session, has_unsupported_options=bool(options)
        )
        if reason is None and not find_one_options_cacheable(sort, collation):
            reason = BypassReason.UNSUPPORTED_OPTIONS
        discriminator, classification = _scalar_key(
            self,
            "find_one",
            filter_query,
            projection,
            collation,
            options=sort,
            reason=reason,
        )
        return self._read_namespace(
            discriminator,
            reason or classification,
            lambda collection: collection.find_one(
                filter_query, projection, collation=collation, **kwargs
            ),
        )

    def find(self, *args: object, **kwargs: object) -> SharedCachedCursor[DocumentType]:
        self._shared._check_open()
        return SharedCachedCursor(self, *args, **kwargs)

    def _find_one_by_id(
        self,
        identity: object,
        filter_query: Mapping[str, Any],
        projection: Mapping[str, Any] | Sequence[str] | None,
        read_shape: object,
        *,
        sort: Sequence[tuple[str, int]] | None,
        collation: CollationInput | None,
    ) -> DocumentType | None:
        keys = _identity_keys(self, identity, read_shape)
        document = _local_select(self, keys)
        if document is not NO_LOCAL_HIT and not isinstance(document, LocalMiss):
            return document  # type: ignore[return-value]
        endpoint = self._shared._endpoint
        value: object
        if isinstance(document, LocalMiss) and not document.recover_socket:
            if self._shared._observation is not None:
                self._shared._observation.misses += 1
            outcome, value = "miss", document
        else:
            message = _identity_message(self, keys)
            reply = endpoint.request(message) if isinstance(message, dict) else None
            outcome, value = _identity_outcome(
                self,
                message,
                reply,
                document if isinstance(document, LocalMiss) else None,
            )
        if outcome == "hit":
            return value  # type: ignore[return-value]
        if outcome != "miss":
            return self._collection.find_one(
                filter_query, projection, sort=sort, collation=collation
            )
        try:
            document = self._forced_collection_handle().find_one(
                filter_query, projection, sort=sort, collation=collation
            )
        except BaseException:
            if value is not None and not isinstance(value, LocalMiss):
                endpoint.send({"op": "discard", "handle": value})
            raise
        if value is not None:
            admission = _admission(
                value,
                document,
                self._collection.codec_options,
                self._shared._max_entry_bytes,
                self._shared._observation,
            )
            if admission is not None:
                endpoint.send(
                    admission, value.reader if isinstance(value, LocalMiss) else None
                )
        return document

    def aggregate(
        self,
        pipeline: Sequence[Mapping[str, Any]],
        session: ClientSession | None = None,
        let: Mapping[str, Any] | None = None,
        comment: object = None,
        **kwargs: object,
    ) -> CommandCursor[DocumentType]:
        self._shared._check_open()
        reason: BypassReason | str | None = self._request_bypass_reason(
            session=session,
            has_unsupported_options=aggregate_has_unsupported_options(
                kwargs, let, comment
            ),
        )
        if reason is not None:
            if self._shared._observation is not None:
                self._shared._observation.record_bypass(reason)
            return self.raw.aggregate(
                pipeline, session=session, let=let, comment=comment, **kwargs
            )
        collation = sync_cursors.prepare_aggregate(self, pipeline, kwargs)
        reason = _shared_collation_reason(collation)
        discriminator = order_sensitive_discriminator_key(
            (
                "aggregate",
                pipeline,
                collation,
                self._codec_identity,
            )
        )
        discriminator, classification = prepare_pipeline_key(pipeline, discriminator)
        reason = reason or classification
        if reason is None:
            reason = self._cache_ineligibility_reason()
        if reason is not None:
            if self._shared._observation is not None:
                self._shared._observation.record_bypass(reason)
            return self.raw.aggregate(
                pipeline, session=session, let=let, comment=comment, **kwargs
            )
        message = _namespace_message(self, discriminator)
        snapshot = _namespace_local(self, message)
        if snapshot is NO_LOCAL_HIT:
            reply = (
                self._shared._endpoint.request(message)
                if isinstance(message, dict)
                else None
            )
            outcome, handle = _identity_outcome(self, message, reply)
            if outcome == "hit":
                snapshot = handle
            elif outcome == "miss" and handle is not None:
                capture = _remote_capture(self, handle, discriminator)
                try:
                    return sync_cursors.aggregate_miss(self, pipeline, capture, kwargs)
                except BaseException:
                    capture.abandon()
                    raise
            else:
                return self.raw.aggregate(
                    pipeline, session=session, let=let, comment=comment, **kwargs
                )
        return sync_cursors.CachedCommandCursor(
            self.raw, {"id": 0, "firstBatch": snapshot, "ns": self.raw.full_name}, None
        )

    def count_documents(
        self,
        filter: Mapping[str, Any],
        *,
        session: ClientSession | None = None,
        **kwargs: object,
    ) -> NonNegativeInt:
        options = count_read_options(kwargs)
        reason = self._request_bypass_reason(
            session=session, has_unsupported_options=options["has_unsupported_options"]
        )
        discriminator, classification = _count_key(
            self, filter, options["cache_options"], reason=reason
        )
        return self._read_namespace(
            discriminator,
            reason or classification,
            lambda collection: collection.count_documents(
                filter, session=session, **kwargs
            ),
            None
            if self._selective_policy is None
            else (filter, options["cache_options"][2], "hint" in kwargs),
        )

    def estimated_document_count(self, **kwargs: object) -> NonNegativeInt:
        reason = self._request_bypass_reason(
            session=None, has_unsupported_options=bool(kwargs)
        )
        discriminator = None
        if reason is None:
            discriminator, reason = _prepare_key(
                ("estimated_document_count", self._codec_identity)
            )
        return self._read_namespace(
            discriminator,
            reason,
            lambda collection: collection.estimated_document_count(**kwargs),
        )

    def distinct(
        self,
        key: str,
        filter: Mapping[str, Any] | None = None,
        *,
        collation: CollationInput | None = None,
        session: ClientSession | None = None,
        **kwargs: object,
    ) -> list[Any]:
        reason = self._request_bypass_reason(
            session=session, has_unsupported_options=bool(kwargs)
        )
        native_options: Mapping[str, Any] = kwargs
        discriminator, classification = _scalar_key(
            self, "distinct", filter, None, collation, options=key, reason=reason
        )
        return self._read_namespace(
            discriminator,
            reason or classification,
            lambda collection: collection.distinct(
                key, filter, collation=collation, session=session, **native_options
            ),
        )


class AsyncSharedCachedCollection[
    DocumentType: Mapping[str, Any],
    Parent: AsyncSharedCachedDatabase[Any],
](async_collection.CollectionView[DocumentType, Parent]):
    __slots__ = ("_default_shape_key", "_selective_policy", "_shared")

    def __init__(
        self,
        database: Parent,
        collection: AsyncCollection[DocumentType],
    ) -> None:
        super().__init__(database, collection)
        self._shared: AsyncSharedCacheManager[DocumentType] = database.manager
        self._default_shape_key = _default_shape_key(self)
        self._selective_policy = collection_policy(
            self._shared._policies, self._namespace()
        )

    async def _cache_ineligibility_reason(self) -> BypassReason | str | None:
        return await self._shared._cache_ineligibility_reason(
            self._namespace(), self._probe_collection
        )

    async def _read_namespace[Value](
        self,
        discriminator: object,
        reason: BypassReason | str | None,
        read: Callable[[AsyncCollection[DocumentType]], Awaitable[Value]],
        count: CountProofInput | None = None,
    ) -> Value:
        self._shared._check_open()
        if reason is None:
            reason = await self._cache_ineligibility_reason()
        if reason is not None:
            if self._shared._observation is not None:
                self._shared._observation.record_bypass(reason)
            return await read(self.raw)
        message = _namespace_message(self, discriminator)
        snapshot = _namespace_local(self, message)
        if snapshot is not NO_LOCAL_HIT:
            return snapshot  # type: ignore[return-value]
        if count is not None and isinstance(message, dict):
            assert self._selective_policy is not None
            filter_document, collation, hinted = count
            _add_proofs(
                message,
                self._selective_policy,
                filter_document,
                collation,
                count=True,
                hinted=hinted,
            )
        reply = (
            await self._shared._endpoint.request(message)
            if isinstance(message, dict)
            else None
        )
        outcome, handle = _identity_outcome(self, message, reply)
        if outcome == "hit":
            return handle  # type: ignore[return-value]
        if outcome != "miss":
            return await read(self.raw)
        try:
            value = await read(self._forced_collection_handle())
        except BaseException:
            if handle is not None:
                self._shared._endpoint.send({"op": "discard", "handle": handle})
            raise
        _publish_scalar(self, handle, value)
        return value

    async def find_one(
        self,
        filter: object = None,
        projection: Mapping[str, Any] | Sequence[str] | None = None,
        *,
        collation: CollationInput | None = None,
        **kwargs: object,
    ) -> DocumentType | None:
        self._shared._check_open()
        prepared = _default_identity_request(
            self, filter, projection, collation, kwargs
        )
        if prepared is not None:
            filter_query, identity, shape, prepared_reason = prepared
            reason: BypassReason | str | None = prepared_reason
            if reason is None:
                reason = await self._cache_ineligibility_reason()
            if reason is None:
                return await self._find_one_by_id(
                    identity, filter_query, projection, shape, sort=None, collation=None
                )
            if self._shared._observation is not None:
                self._shared._observation.record_bypass(reason)
        else:
            anchor, _remainder = extract_id_anchor(filter)
            if (
                anchor is not NO_IDENTITY
                and _shared_collation_reason(collation) is None
            ):
                return await self._find_one_anchored(
                    filter, projection, collation, kwargs
                )
            return await self._generic_find_one(filter, projection, collation, kwargs)
        return await self.raw.find_one(
            filter, projection, collation=collation, **kwargs
        )

    async def _find_one_anchored(
        self,
        filter_query: object,
        projection: Mapping[str, Any] | Sequence[str] | None,
        collation: CollationInput | None,
        kwargs: Mapping[str, Any],
    ) -> DocumentType | None:
        options = dict(kwargs)
        session = options.pop("session", None)
        sort = options.pop("sort", None)
        reason, query, _key, identity, _remainder, read_shape = self._classify_find_one(
            filter_query,
            projection,
            sort,
            collation,
            session=session,
            has_unsupported_options=bool(options),
        )
        bypass = (
            reason if reason is not None else await self._cache_ineligibility_reason()
        )
        if bypass is None:
            return await self._find_one_by_id(
                identity, query, projection, read_shape, sort=sort, collation=collation
            )
        if self._shared._observation is not None:
            self._shared._observation.record_bypass(bypass)
        return await self.raw.find_one(
            filter_query, projection, collation=collation, **kwargs
        )

    async def _generic_find_one(
        self,
        filter_query: object,
        projection: Mapping[str, Any] | Sequence[str] | None,
        collation: CollationInput | None,
        kwargs: Mapping[str, Any],
    ) -> DocumentType | None:
        options = dict(kwargs)
        session = options.pop("session", None)
        sort = options.pop("sort", None)
        filter_query = normalize_find_one_filter(filter_query)
        reason = self._request_bypass_reason(
            session=session, has_unsupported_options=bool(options)
        )
        if reason is None and not find_one_options_cacheable(sort, collation):
            reason = BypassReason.UNSUPPORTED_OPTIONS
        discriminator, classification = _scalar_key(
            self,
            "find_one",
            filter_query,
            projection,
            collation,
            options=sort,
            reason=reason,
        )
        return await self._read_namespace(
            discriminator,
            reason or classification,
            lambda collection: collection.find_one(
                filter_query, projection, collation=collation, **kwargs
            ),
        )

    def find(
        self, *args: object, **kwargs: object
    ) -> AsyncSharedCachedCursor[DocumentType]:
        self._shared._check_open()
        return AsyncSharedCachedCursor(self, *args, **kwargs)

    async def _find_one_by_id(
        self,
        identity: object,
        filter_query: Mapping[str, Any],
        projection: Mapping[str, Any] | Sequence[str] | None,
        read_shape: object,
        *,
        sort: Sequence[tuple[str, int]] | None,
        collation: CollationInput | None,
    ) -> DocumentType | None:
        keys = _identity_keys(self, identity, read_shape)
        document = _local_select(self, keys)
        if document is not NO_LOCAL_HIT and not isinstance(document, LocalMiss):
            return document  # type: ignore[return-value]
        endpoint = self._shared._endpoint
        value: object
        if isinstance(document, LocalMiss) and not document.recover_socket:
            if self._shared._observation is not None:
                self._shared._observation.misses += 1
            outcome, value = "miss", document
        else:
            message = _identity_message(self, keys)
            reply = (
                await endpoint.request(message) if isinstance(message, dict) else None
            )
            outcome, value = _identity_outcome(
                self,
                message,
                reply,
                document if isinstance(document, LocalMiss) else None,
            )
        if outcome == "hit":
            return value  # type: ignore[return-value]
        if outcome != "miss":
            return await self._collection.find_one(
                filter_query, projection, sort=sort, collation=collation
            )
        try:
            document = await self._forced_collection_handle().find_one(
                filter_query, projection, sort=sort, collation=collation
            )
        except BaseException:
            if value is not None and not isinstance(value, LocalMiss):
                endpoint.send({"op": "discard", "handle": value})
            raise
        if value is not None:
            admission = _admission(
                value,
                document,
                self._collection.codec_options,
                self._shared._max_entry_bytes,
                self._shared._observation,
            )
            if admission is not None:
                endpoint.send(
                    admission, value.reader if isinstance(value, LocalMiss) else None
                )
        return document

    async def aggregate(
        self,
        pipeline: Sequence[Mapping[str, Any]],
        session: AsyncClientSession | None = None,
        let: Mapping[str, Any] | None = None,
        comment: object = None,
        **kwargs: object,
    ) -> AsyncCommandCursor[DocumentType]:
        self._shared._check_open()
        reason: BypassReason | str | None = self._request_bypass_reason(
            session=session,
            has_unsupported_options=aggregate_has_unsupported_options(
                kwargs, let, comment
            ),
        )
        if reason is not None:
            if self._shared._observation is not None:
                self._shared._observation.record_bypass(reason)
            return await self.raw.aggregate(
                pipeline, session=session, let=let, comment=comment, **kwargs
            )
        collation = async_cursors.prepare_aggregate(self, pipeline, kwargs)
        reason = _shared_collation_reason(collation)
        discriminator = order_sensitive_discriminator_key(
            (
                "aggregate",
                pipeline,
                collation,
                self._codec_identity,
            )
        )
        discriminator, classification = prepare_pipeline_key(pipeline, discriminator)
        reason = reason or classification
        if reason is None:
            reason = await self._cache_ineligibility_reason()
        if reason is not None:
            if self._shared._observation is not None:
                self._shared._observation.record_bypass(reason)
            return await self.raw.aggregate(
                pipeline, session=session, let=let, comment=comment, **kwargs
            )
        message = _namespace_message(self, discriminator)
        snapshot = _namespace_local(self, message)
        if snapshot is NO_LOCAL_HIT:
            reply = (
                await self._shared._endpoint.request(message)
                if isinstance(message, dict)
                else None
            )
            outcome, handle = _identity_outcome(self, message, reply)
            if outcome == "hit":
                snapshot = handle
            elif outcome == "miss" and handle is not None:
                capture = _remote_capture(self, handle, discriminator)
                try:
                    return await async_cursors.aggregate_miss(
                        self, pipeline, capture, kwargs
                    )
                except BaseException:
                    capture.abandon()
                    raise
            else:
                return await self.raw.aggregate(
                    pipeline, session=session, let=let, comment=comment, **kwargs
                )
        return async_cursors.CachedCommandCursor(
            self.raw, {"id": 0, "firstBatch": snapshot, "ns": self.raw.full_name}, None
        )

    async def count_documents(
        self,
        filter: Mapping[str, Any],
        *,
        session: AsyncClientSession | None = None,
        **kwargs: object,
    ) -> NonNegativeInt:
        options = count_read_options(kwargs)
        reason = self._request_bypass_reason(
            session=session, has_unsupported_options=options["has_unsupported_options"]
        )
        discriminator, classification = _count_key(
            self, filter, options["cache_options"], reason=reason
        )
        return await self._read_namespace(
            discriminator,
            reason or classification,
            lambda collection: collection.count_documents(
                filter, session=session, **kwargs
            ),
            None
            if self._selective_policy is None
            else (filter, options["cache_options"][2], "hint" in kwargs),
        )

    async def estimated_document_count(self, **kwargs: object) -> NonNegativeInt:
        reason = self._request_bypass_reason(
            session=None, has_unsupported_options=bool(kwargs)
        )
        discriminator = None
        if reason is None:
            discriminator, reason = _prepare_key(
                ("estimated_document_count", self._codec_identity)
            )
        return await self._read_namespace(
            discriminator,
            reason,
            lambda collection: collection.estimated_document_count(**kwargs),
        )

    async def distinct(
        self,
        key: str,
        filter: Mapping[str, Any] | None = None,
        *,
        collation: CollationInput | None = None,
        session: AsyncClientSession | None = None,
        **kwargs: object,
    ) -> list[Any]:
        reason = self._request_bypass_reason(
            session=session, has_unsupported_options=bool(kwargs)
        )
        native_options: Mapping[str, Any] = kwargs
        discriminator, classification = _scalar_key(
            self, "distinct", filter, None, collation, options=key, reason=reason
        )
        return await self._read_namespace(
            discriminator,
            reason or classification,
            lambda collection: collection.distinct(
                key, filter, collation=collation, session=session, **native_options
            ),
        )
