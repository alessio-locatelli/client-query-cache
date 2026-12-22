from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, Self

from pymongo import ReadPreference
from pymongo.asynchronous.collection import AsyncCollection
from pymongo.collation import Collation
from pymongo.errors import PyMongoError
from pymongo.read_concern import ReadConcern

from client_query_cache._core.canonical import canonicalize, is_canonicalizable
from client_query_cache._core.codec import codec_identity_key
from client_query_cache._core.collation import collation_document
from client_query_cache._core.collection_metadata import (
    SYSTEM_COLLECTION_PREFIX,
    SYSTEM_COLLECTION_PROBE,
    CollectionMetadata,
    interpret_list_collections_entry,
)
from client_query_cache._core.count_reads import count_read_options
from client_query_cache._core.cursor_capture import CursorCapture
from client_query_cache._core.entries import AdmissionOutcome
from client_query_cache._core.errors import UnsupportedCacheRequestError
from client_query_cache._core.find_one_reads import (
    effective_find_one_collation,
    find_one_read_shape,
    find_one_read_shape_key,
    generic_find_one_discriminator,
    normalize_find_one_filter,
)
from client_query_cache._core.identity_reads import (
    NO_IDENTITY,
    extract_id_anchor,
    normalize_identity_for_cache_key,
    prepare_resolved_identity,
)
from client_query_cache._core.keys import NamespaceId, canonical_alias_key
from client_query_cache._core.order_sensitive_keys import (
    canonical_discriminator_key,
    order_sensitive_discriminator_key,
)
from client_query_cache._core.projection import (
    ensure_id_present_for_resolution,
    without_id,
)
from client_query_cache._core.read_classification import (
    aggregate_has_unsupported_options,
    find_one_bypass_reason,
    prepare_pipeline_key,
    prepare_query_key,
    request_bypass_reason,
)
from client_query_cache._core.selective_invalidation import (
    capture_read,
    collection_policy,
)
from client_query_cache._core.snapshots import BypassReason
from client_query_cache._core.traversal import (
    declared_attribute_names,
    ensure_subcollection_name,
)
from client_query_cache._core.unique_keys import match_unique_key
from client_query_cache._types import NonNegativeInt
from client_query_cache.asynchronous._cursors import (
    CachedCommandCursor,
    CachedCursor,
    aggregate_miss,
    prepare_aggregate,
)

if TYPE_CHECKING:
    from pymongo.asynchronous.client_session import AsyncClientSession
    from pymongo.asynchronous.command_cursor import AsyncCommandCursor
    from pymongo.asynchronous.cursor import AsyncCursor
    from pymongo.asynchronous.database import AsyncDatabase

    from client_query_cache._core.collection_metadata import CollectionProbeResult
    from client_query_cache._core.keys import AliasKey
    from client_query_cache._core.unique_keys import UniqueKeyDefinition
    from client_query_cache.asynchronous._database import CachedDatabase, DatabaseView

_FORCED_READ_CONCERN = ReadConcern("majority")
_COLLECTION_ATTRIBUTE_NAMES = declared_attribute_names(AsyncCollection)

logger = logging.getLogger("client_query_cache.asynchronous.collection")

type _CollationIn = Collation | Mapping[str, Any]


class CollectionView[
    DocumentType: Mapping[str, Any],
    Parent: DatabaseView[Any, Any],
]:
    __slots__ = (
        "_codec_identity",
        "_collection",
        "_database",
        "_find_one_default_shape",
        "_forced_collection",
        "_forced_database",
        "_namespace_id",
    )

    def __init__(
        self, database: Parent, collection: AsyncCollection[DocumentType]
    ) -> None:
        self._database = database
        self._collection = collection
        self._namespace_id = NamespaceId(database.name, collection.name)
        self._codec_identity = codec_identity_key(collection.codec_options)
        default_shape = find_one_read_shape(None, None, None, self._codec_identity)
        try:
            self._find_one_default_shape = canonicalize(default_shape)
        except UnsupportedCacheRequestError:
            self._find_one_default_shape = default_shape
        self._forced_collection: AsyncCollection[DocumentType] | None = None
        self._forced_database: AsyncDatabase[DocumentType] | None = None

    @property
    def database(self) -> Parent:
        return self._database

    @property
    def name(self) -> str:
        return self._collection.name

    @property
    def raw(self) -> AsyncCollection[DocumentType]:
        return self._collection

    def __getitem__(self, name: str) -> Self:
        return type(self)(self._database, self._collection[name])

    def __getattr__(self, name: str) -> Self:
        ensure_subcollection_name(self, name, _COLLECTION_ATTRIBUTE_NAMES)
        return self[name]

    def _namespace(self) -> NamespaceId:
        return self._namespace_id

    def _request_bypass_reason(
        self, *, session: AsyncClientSession | None, has_unsupported_options: bool
    ) -> BypassReason | None:
        return request_bypass_reason(
            session,
            self._collection.read_preference,
            self._collection.read_concern.level,
            has_unsupported_options=has_unsupported_options,
            bound_session=getattr(
                self._collection.database.client, "_get_bound_session", None
            ),
        )

    def _classify_find_one(
        self,
        filter: object,
        projection: Mapping[str, Any] | Sequence[str] | None,
        sort: Sequence[tuple[str, int]] | None,
        collation: _CollationIn | None,
        *,
        session: AsyncClientSession | None,
        has_unsupported_options: bool,
    ) -> tuple[
        BypassReason | None,
        Mapping[str, Any],
        object,
        object,
        Mapping[str, Any],
        object,
    ]:
        filter_query = normalize_find_one_filter(filter)
        reason = self._request_bypass_reason(
            session=session, has_unsupported_options=has_unsupported_options
        ) or find_one_bypass_reason(filter_query, projection, sort, collation)
        filter_key: object = filter_query
        identity: object = NO_IDENTITY
        remainder: Mapping[str, Any] = filter_query
        read_shape: object = None
        if reason is None:
            identity, remainder = extract_id_anchor(filter)
            explicit_collation = effective_find_one_collation(collation, None)
            try:
                read_shape = (
                    canonicalize(self._find_one_default_shape)
                    if not remainder
                    and projection is None
                    and sort is None
                    and explicit_collation is None
                    else find_one_read_shape_key(
                        projection,
                        sort,
                        explicit_collation,
                        self._codec_identity,
                        remainder,
                    )
                )
                if identity is NO_IDENTITY:
                    filter_key = canonical_discriminator_key(filter_query)
                elif not is_canonicalizable(identity):
                    reason = BypassReason.UNCANONICALIZABLE_KEY
            except UnsupportedCacheRequestError:
                reason = BypassReason.UNCANONICALIZABLE_KEY
        return reason, filter_query, filter_key, identity, remainder, read_shape

    def _forced_collection_handle(self) -> AsyncCollection[DocumentType]:
        if self._forced_collection is None:
            self._forced_collection = self._collection.with_options(
                read_preference=ReadPreference.PRIMARY,
                read_concern=_FORCED_READ_CONCERN,
            )
        return self._forced_collection

    def _forced_database_handle(self) -> AsyncDatabase[DocumentType]:
        if self._forced_database is None:
            self._forced_database = self._database.raw.with_options(
                read_preference=ReadPreference.PRIMARY,
                read_concern=_FORCED_READ_CONCERN,
            )
        return self._forced_database

    async def _probe_collection(self) -> CollectionProbeResult | None:
        if self.name.startswith(SYSTEM_COLLECTION_PREFIX):
            return SYSTEM_COLLECTION_PROBE
        try:
            cursor = await self._forced_database_handle().list_collections(
                filter={"name": self.name}
            )
            entries = await cursor.to_list(length=1)
        except PyMongoError:
            logger.warning(
                "collection-type probe failed; this read bypasses the cache",
                extra={"database": self._database.name, "collection": self.name},
                exc_info=True,
            )
            return None
        entry = entries[0] if entries else None
        return interpret_list_collections_entry(entry)


class CachedCollection[DocumentType: Mapping[str, Any]](
    CollectionView[DocumentType, "CachedDatabase[DocumentType]"]
):
    __slots__ = ("_cache", "_count_limit_enabled", "_selective_policy")

    def __init__(
        self,
        database: CachedDatabase[DocumentType],
        collection: AsyncCollection[DocumentType],
    ) -> None:
        super().__init__(database, collection)
        self._cache = database.manager._cache  # noqa: SLF001 - Manager owns the cache core.
        self._count_limit_enabled = self._cache.max_entries is not None
        self._selective_policy = collection_policy(
            database.manager._invalidation,  # noqa: SLF001 - Manager owns immutable policies.
            self._namespace_id,
        )

    async def find_one(
        self,
        filter: object = None,
        projection: Mapping[str, Any] | Sequence[str] | None = None,
        *,
        sort: Sequence[tuple[str, int]] | None = None,
        collation: _CollationIn | None = None,
        session: AsyncClientSession | None = None,
        **kwargs: object,
    ) -> DocumentType | None:
        reason, filter_query, filter_key, identity, remainder, read_shape = (
            self._classify_find_one(
                filter,
                projection,
                sort,
                collation,
                session=session,
                has_unsupported_options=bool(kwargs),
            )
        )
        codec_options = self._collection.codec_options
        eligibility = await self._cache_eligibility() if reason is None else reason
        if not isinstance(eligibility, CollectionMetadata):
            if self._database.manager.enable_telemetry:
                self._record_bypass(eligibility)
            return await self._collection.find_one(
                filter,
                projection,
                sort=sort,
                collation=collation,
                session=session,
                **kwargs,
            )
        effective_collation = effective_find_one_collation(
            collation, eligibility.default_collation
        )
        if collation is None and effective_collation is not None:
            read_shape = find_one_read_shape_key(
                projection,
                sort,
                effective_collation,
                self._codec_identity,
                remainder,
            )
        if identity is not NO_IDENTITY and effective_collation is None:
            return await self._find_one_by_id(
                identity,
                filter_query,
                projection,
                read_shape,
                sort=sort,
                collation=collation,
            )
        namespace = self._namespace()
        cache = self._cache
        known_keys = await self._database.manager._unique_keys_for(namespace)  # noqa: SLF001 - Manager owns namespace index metadata.
        unique_key_match = (
            match_unique_key(filter_query, known_keys, effective_collation)
            if identity is NO_IDENTITY and known_keys is not None
            else None
        )
        if unique_key_match is None:
            discriminator = generic_find_one_discriminator(
                filter_key,
                read_shape,
                cache.current_index_generation(namespace),
            )
            discovers_unique_keys = identity is NO_IDENTITY and known_keys is None
            lookup_result = cache.lookup_namespace(
                namespace,
                discriminator,
                codec_options=codec_options,
                defer_miss=discovers_unique_keys,
            )
            if lookup_result.hit:
                return lookup_result.value  # type: ignore[no-any-return]
            if discovers_unique_keys:
                unique_key_match = await self._match_unique_key(
                    filter_query, effective_collation
                )
                if (
                    unique_key_match is None
                    and lookup_result.deferred_miss
                    and cache.enable_telemetry
                ):
                    cache.record_miss()
        if unique_key_match is not None:
            key_definition, key_values = unique_key_match
            return await self._find_one_by_unique_key(
                key_definition,
                key_values,
                filter_query,
                projection,
                read_shape,
                sort=sort,
                collation=collation,
            )
        if not cache.is_database_available(namespace.database):
            return await self._collection.find_one(
                filter, projection, sort=sort, collation=collation, session=session
            )
        capture = cache.capture_namespace_generation(namespace)
        document = await self._forced_collection_handle().find_one(
            filter, projection, sort=sort, collation=collation
        )
        cache.admit_namespace(
            capture, discriminator, document, codec_options=codec_options
        )
        return document

    def find(self, *args: object, **kwargs: object) -> AsyncCursor[DocumentType]:
        return CachedCursor(self, *args, **kwargs)

    async def aggregate(
        self,
        pipeline: Sequence[Mapping[str, Any]],
        session: AsyncClientSession | None = None,
        let: Mapping[str, Any] | None = None,
        comment: object = None,
        **kwargs: object,
    ) -> AsyncCommandCursor[DocumentType]:
        reason = self._request_bypass_reason(
            session=session,
            has_unsupported_options=aggregate_has_unsupported_options(
                kwargs, let, comment
            ),
        )
        if reason is not None:
            if self._database.manager.enable_telemetry:
                self._record_bypass(reason)
            return await self.raw.aggregate(
                pipeline,
                session=session,
                let=let,
                comment=comment,
                **kwargs,
            )
        # Use native local preparation before lookup, including on a warm entry.
        collation = prepare_aggregate(self, pipeline, kwargs)
        codec_options = self.raw.codec_options
        discriminator = order_sensitive_discriminator_key(
            (
                "aggregate",
                pipeline,
                collation,
                self._codec_identity,
            )
        )
        discriminator, reason = prepare_pipeline_key(pipeline, discriminator)
        if reason is None:
            reason = await self._cache_ineligibility_reason()
        if reason is not None:
            if self._database.manager.enable_telemetry:
                self._record_bypass(reason)
            return await self.raw.aggregate(
                pipeline,
                session=session,
                let=let,
                comment=comment,
                **kwargs,
            )
        namespace = self._namespace()
        cache = self._cache
        lookup = cache.lookup_namespace(
            namespace, discriminator, codec_options=codec_options
        )
        if lookup.hit:
            return CachedCommandCursor(
                self.raw,
                {"id": 0, "firstBatch": lookup.value, "ns": self.raw.full_name},
                None,
            )
        if not cache.is_database_available(namespace.database):
            return await self.raw.aggregate(
                pipeline,
                session=session,
                let=let,
                comment=comment,
                **kwargs,
            )
        capture = CursorCapture(
            cache,
            cache.capture_namespace_generation(namespace),
            discriminator,
            codec_options,
        )
        return await aggregate_miss(self, pipeline, capture, kwargs)

    async def count_documents(
        self,
        filter: Mapping[str, Any],
        *,
        session: AsyncClientSession | None = None,
        **kwargs: object,
    ) -> NonNegativeInt:
        options = count_read_options(kwargs)
        codec_options = self._collection.codec_options
        discriminator = order_sensitive_discriminator_key(
            (
                "count_documents",
                filter,
                *options["cache_options"],
                self._codec_identity,
            )
        )
        reason = self._request_bypass_reason(
            session=session, has_unsupported_options=options["has_unsupported_options"]
        )
        if reason is None:
            discriminator, reason = prepare_query_key(filter, None, discriminator)
        metadata = None
        if reason is None:
            eligibility = await self._cache_eligibility()
            if isinstance(eligibility, BypassReason):
                reason = eligibility
            else:
                metadata = eligibility
        if reason is not None:
            if self._database.manager.enable_telemetry:
                self._record_bypass(reason)
            return await self._collection.count_documents(
                filter, session=session, **kwargs
            )
        namespace = self._namespace()
        cache = self._cache
        lookup_result = cache.lookup_namespace(
            namespace, discriminator, codec_options=codec_options
        )
        if lookup_result.hit:
            return lookup_result.value  # type: ignore[no-any-return]
        if not cache.is_database_available(namespace.database):
            return await self._collection.count_documents(
                filter, session=session, **kwargs
            )
        policy = self._selective_policy
        selective = policy is not None
        if policy is not None:
            try:
                collation = kwargs["collation"]
            except KeyError:
                collation = None
            capture = capture_read(
                cache,
                namespace,
                policy,
                metadata,
                filter,
                collation=collation,
                count=True,
                hinted="hint" in kwargs,
            )
        else:
            capture = cache.capture_namespace_generation(namespace)
        try:
            count = await self._forced_collection_handle().count_documents(
                filter, session=session, **kwargs
            )
            cache.admit_namespace(
                capture, discriminator, count, codec_options=codec_options
            )
        finally:
            if selective:
                capture.release()
        return count

    async def estimated_document_count(self, **kwargs: object) -> NonNegativeInt:
        reason = (
            self._request_bypass_reason(
                session=None, has_unsupported_options=bool(kwargs)
            )
            or await self._cache_ineligibility_reason()
        )
        if reason is not None:
            if self._database.manager.enable_telemetry:
                self._record_bypass(reason)
            return await self._collection.estimated_document_count(**kwargs)
        namespace = self._namespace()
        discriminator = ("estimated_document_count",)
        cache = self._cache
        codec_options = self._collection.codec_options
        lookup_result = cache.lookup_namespace(
            namespace, discriminator, codec_options=codec_options
        )
        if lookup_result.hit:
            return lookup_result.value  # type: ignore[no-any-return]
        if not cache.is_database_available(namespace.database):
            return await self._collection.estimated_document_count()
        capture = cache.capture_namespace_generation(namespace)
        count = await self._forced_collection_handle().estimated_document_count()
        cache.admit_namespace(
            capture, discriminator, count, codec_options=codec_options
        )
        return count

    async def distinct(
        self,
        key: str,
        filter: Mapping[str, Any] | None = None,
        *,
        collation: _CollationIn | None = None,
        session: AsyncClientSession | None = None,
        **kwargs: object,
    ) -> list[Any]:
        codec_options = self._collection.codec_options
        discriminator = order_sensitive_discriminator_key(
            (
                "distinct",
                key,
                filter,
                collation_document(collation),
                self._codec_identity,
            )
        )
        native_options: Mapping[str, Any] = kwargs
        reason = self._request_bypass_reason(
            session=session, has_unsupported_options=bool(kwargs)
        )
        if reason is None:
            discriminator, reason = prepare_query_key(filter, None, discriminator)
        if reason is None:
            reason = await self._cache_ineligibility_reason()
        if reason is not None:
            if self._database.manager.enable_telemetry:
                self._record_bypass(reason)
            return await self._collection.distinct(
                key,
                filter,
                collation=collation,
                session=session,
                **native_options,
            )
        namespace = self._namespace()
        cache = self._cache
        lookup_result = cache.lookup_namespace(
            namespace, discriminator, codec_options=codec_options
        )
        if lookup_result.hit:
            return lookup_result.value  # type: ignore[no-any-return]
        if not cache.is_database_available(namespace.database):
            return await self._collection.distinct(
                key,
                filter,
                collation=collation,
                session=session,
                **native_options,
            )
        capture = cache.capture_namespace_generation(namespace)
        values = await self._forced_collection_handle().distinct(
            key, filter, collation=collation
        )
        cache.admit_namespace(
            capture, discriminator, values, codec_options=codec_options
        )
        return values

    async def _find_one_by_id(
        self,
        identity: object,
        filter_query: Mapping[str, Any],
        projection: Mapping[str, Any] | Sequence[str] | None,
        read_shape: object,
        *,
        sort: Sequence[tuple[str, int]] | None,
        collation: _CollationIn | None,
    ) -> DocumentType | None:
        namespace = self._namespace()
        cache = self._cache
        codec_options = self._collection.codec_options
        cache_identity = normalize_identity_for_cache_key(
            identity, codec_options, self._database.manager.client.codec_options
        )
        if not is_canonicalizable(cache_identity):
            if self._database.manager.enable_telemetry:
                self._record_bypass(BypassReason.UNCANONICALIZABLE_KEY)
            return await self._collection.find_one(
                filter_query, projection, sort=sort, collation=collation
            )
        lookup_result = cache.lookup_identity(
            namespace, cache_identity, read_shape, codec_options=codec_options
        )
        if lookup_result.hit:
            return lookup_result.value  # type: ignore[no-any-return]
        if not cache.is_database_available(namespace.database):
            return await self._collection.find_one(
                filter_query, projection, sort=sort, collation=collation
            )
        capture = cache.begin_identity_admission(namespace, cache_identity)
        try:
            document = await self._forced_collection_handle().find_one(
                filter_query, projection, sort=sort, collation=collation
            )
        except BaseException:
            capture.release()
            raise
        cache.admit_identity(capture, read_shape, document, codec_options=codec_options)
        return document

    async def _match_unique_key(
        self, filter_query: object, effective_collation: Mapping[str, Any] | None
    ) -> tuple[UniqueKeyDefinition, tuple[Any, ...]] | None:
        keys = await self._database.manager._unique_keys_for(  # noqa: SLF001 - Manager owns namespace index metadata.
            self._namespace(), self._list_indexes_probe
        )
        if not keys:
            return None
        return match_unique_key(filter_query, keys, effective_collation)

    async def _find_one_by_unique_key(
        self,
        key_definition: UniqueKeyDefinition,
        key_values: tuple[Any, ...],
        original_filter: Mapping[str, Any],
        projection: Mapping[str, Any] | Sequence[str] | None,
        read_shape: object,
        *,
        sort: Sequence[tuple[str, int]] | None,
        collation: _CollationIn | None,
    ) -> DocumentType | None:
        namespace = self._namespace()
        cache = self._cache
        codec_options = self._collection.codec_options
        alias = canonical_alias_key(
            key_definition.fields, key_values, key_definition.collation
        )
        discriminator = (alias, read_shape)

        resolved_identity = cache.resolve_alias(
            namespace, key_definition.fields, key_values, key_definition.collation
        )
        if resolved_identity is not None:
            if self._count_limit_enabled:
                lookup_result = cache.lookup_identity_deferred(
                    namespace,
                    resolved_identity,
                    read_shape,
                    codec_options=codec_options,
                )
            else:
                lookup_result = cache.lookup_identity(
                    namespace,
                    resolved_identity,
                    read_shape,
                    codec_options=codec_options,
                )
            if lookup_result.hit:
                return lookup_result.value  # type: ignore[no-any-return]
            if not cache.is_database_available(namespace.database):
                return await self._collection.find_one(
                    original_filter, projection, sort=sort, collation=collation
                )
            if not self._count_limit_enabled:
                return await self._resolve_unique_key_read(
                    alias,
                    discriminator,
                    original_filter,
                    projection,
                    read_shape,
                    sort=sort,
                    collation=collation,
                    previous_identity=resolved_identity,
                )

        lookup_result = cache.lookup_namespace(
            namespace, discriminator, codec_options=codec_options
        )
        if lookup_result.hit:
            return lookup_result.value  # type: ignore[no-any-return]
        if not cache.is_database_available(namespace.database):
            return await self._collection.find_one(
                original_filter, projection, sort=sort, collation=collation
            )
        return await self._resolve_unique_key_read(
            alias,
            discriminator,
            original_filter,
            projection,
            read_shape,
            sort=sort,
            collation=collation,
            previous_identity=resolved_identity,
        )

    async def _resolve_unique_key_read(
        self,
        alias: AliasKey,
        discriminator: object,
        original_filter: Mapping[str, Any],
        projection: Mapping[str, Any] | Sequence[str] | None,
        read_shape: object,
        *,
        sort: Sequence[tuple[str, int]] | None,
        collation: _CollationIn | None,
        previous_identity: object | None = None,
    ) -> DocumentType | None:
        namespace = self._namespace()
        cache = self._cache
        codec_options = self._collection.codec_options
        capture = cache.capture_namespace_generation(namespace)
        server_projection, exclude_id = ensure_id_present_for_resolution(projection)
        document = await self._forced_collection_handle().find_one(
            original_filter, server_projection, sort=sort, collation=collation
        )
        if document is None:
            if previous_identity is not None:
                cache.discard_stale_alias(capture, alias, previous_identity)
            cache.discard_namespace_entry(capture, discriminator)
            cache.admit_namespace(
                capture, discriminator, None, codec_options=codec_options
            )
            return None
        raw_identity = document["_id"]
        if exclude_id:
            document = without_id(  # type: ignore[assignment]
                document, codec_options
            )
        cache_identity = normalize_identity_for_cache_key(
            raw_identity, codec_options, self._database.manager.client.codec_options
        )
        cache_identity = prepare_resolved_identity(cache_identity)
        if cache_identity is not None:
            if not self._count_limit_enabled:
                cache.discard_namespace_entry(capture, discriminator)
            outcome = cache.admit_unique_key_match(
                capture,
                discriminator,
                cache_identity,
                read_shape,
                document,
                alias=alias,
                codec_options=codec_options,
            )
            if previous_identity is not None and (
                outcome is not AdmissionOutcome.ADMITTED
                or previous_identity != cache_identity
            ):
                cache.discard_stale_alias(capture, alias, previous_identity)
        elif previous_identity is not None:
            cache.discard_stale_alias(capture, alias, previous_identity)
            cache.discard_namespace_entry(capture, discriminator)
        return document

    def _record_bypass(self, reason: BypassReason) -> None:
        self._cache.record_bypass(reason)

    async def _cache_eligibility(self) -> BypassReason | CollectionMetadata:
        return await self._database.manager._cache_eligibility(  # noqa: SLF001 - Manager owns namespace cache eligibility.
            self._namespace(), self._probe_collection
        )

    async def _cache_ineligibility_reason(self) -> BypassReason | None:
        return await self._database.manager._cache_ineligibility_reason(  # noqa: SLF001 - Manager owns namespace cache eligibility.
            self._namespace(), self._probe_collection
        )

    async def _list_indexes_probe(self) -> Sequence[Mapping[str, Any]] | None:
        try:
            cursor = await self._forced_collection_handle().list_indexes()
            return await cursor.to_list()
        except PyMongoError:
            logger.warning(
                "index metadata probe failed; unique-key discovery is skipped for "
                "this read",
                extra={"database": self._database.name, "collection": self.name},
                exc_info=True,
            )
            return None
