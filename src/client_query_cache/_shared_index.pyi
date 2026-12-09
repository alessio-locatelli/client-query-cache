from collections.abc import Callable, Hashable, Mapping, Sequence
from typing import final

from client_query_cache._core.config import CacheConfig
from client_query_cache._core.contracts import LocalCacheCore as _LocalCacheCore
from client_query_cache._core.entries import AdmissionOutcome
from client_query_cache._core.find_reads import FindSource
from client_query_cache._core.keys import NamespaceId
from client_query_cache._types import (
    NonNegativeInt,
    PositiveFloat,
    PositiveInt,
)

@final
class OwnerIndex:
    def __init__(
        self,
        slots: PositiveInt,
        arena_bytes: PositiveInt,
        databases: PositiveInt,
        namespaces: PositiveInt,
        incarnation: NonNegativeInt,
        expiry_ns: NonNegativeInt,
    ) -> None: ...
    def reader_descriptor(self) -> NonNegativeInt: ...
    def published(self) -> NonNegativeInt: ...
    def set_progress(
        self, database: NonNegativeInt, monotonic_ns: NonNegativeInt
    ) -> None: ...
    def session_ring(
        self, tokens: PositiveInt, admission_bytes: PositiveInt
    ) -> SessionRing: ...

@final
class SessionRing:
    def descriptor(self) -> NonNegativeInt: ...
    def close_descriptor(self) -> None: ...
    def drain_admissions(
        self, max_frames: NonNegativeInt | None = None
    ) -> list[bytes]: ...

@final
class ReaderIndex:
    def __init__(
        self, index_descriptor: NonNegativeInt, ring_descriptor: NonNegativeInt
    ) -> None: ...
    @property
    def incarnation(self) -> NonNegativeInt: ...
    @property
    def detached(self) -> bool: ...
    def lookup(
        self,
        database: NonNegativeInt,
        namespace: NonNegativeInt,
        epoch: NonNegativeInt,
        identity: bytes,
        shape: bytes,
    ) -> bytes | None: ...
    def detach(self) -> None: ...
    def capture(
        self, database: NonNegativeInt, namespace: NonNegativeInt, epoch: NonNegativeInt
    ) -> tuple[NonNegativeInt, NonNegativeInt, NonNegativeInt] | None: ...
    def enqueue_admission(self, frame: bytes) -> bool: ...

@final
class EncodedArray:
    def __init__(self, limit: NonNegativeInt) -> None: ...
    @property
    def retained_bytes(self) -> NonNegativeInt: ...
    def append(self, envelope: bytes) -> bool: ...
    def finish(self) -> bytes: ...
    def clear(self) -> None: ...

@final
class Canonicalizer:
    def __init__(
        self,
        canonical_tag: type,
        pending_tag: type,
        mapping: object,
        sequence: object,
        boolean: object,
        mapping_abc: type,
        sequence_abc: type,
        unsupported: type[Exception],
        generic: Callable[[object], Hashable],
    ) -> None: ...
    def canonical(self, value: object) -> Hashable: ...

@final
class OrderedKeys:
    def __init__(
        self,
        canonicalizer: Canonicalizer,
        pending_tags: tuple[object, object, object, object],
        int64_type: type,
        decimal_type: type,
        generic: Callable[[object], object],
        generic_discriminator: Callable[[object], object],
    ) -> None: ...
    def key(self, value: object) -> Hashable: ...
    def discriminator(self, value: object) -> Hashable: ...
    def pending_key(self, value: object) -> object: ...
    def pending_discriminator(self, value: object) -> object: ...

@final
class UnsafeScan:
    def __init__(
        self,
        key_set: frozenset[str],
        variables: frozenset[str],
        prefixes: tuple[str, ...],
        mapping_abc: type,
        sequence_abc: type,
        generic: Callable[[object, frozenset[str]], bool],
    ) -> None: ...
    def __call__(self, node: object) -> bool: ...

@final
class FindKeyEncoder:
    def encode(
        self, family: object, limit: object, scalar_encoder: Callable[[object], bytes]
    ) -> tuple[bytes, bytes]: ...
    def wrap(
        self, family: bytes, limit: object, scalar_encoder: Callable[[object], bytes]
    ) -> bytes: ...

def find_key_encoder(tags: Mapping[NonNegativeInt, str]) -> FindKeyEncoder: ...

@final
class LocalCapture:
    @property
    def namespace(self) -> NamespaceId: ...
    def release(self) -> None: ...

class LocalCacheCore(_LocalCacheCore):
    def begin_identity_admission(
        self, namespace: NamespaceId, identity: object
    ) -> LocalCapture: ...
    def capture_namespace_generation(
        self,
        namespace: NamespaceId,
        *,
        partition: bytes | None = None,
        dependencies: Sequence[str] | None = None,
        expected_epoch: NonNegativeInt | None = None,
    ) -> LocalCapture: ...

@final
class SharedOwnerCore(LocalCacheCore):
    def __init__(
        self,
        config: CacheConfig,
        index: OwnerIndex,
        databases: list[str],
        namespaces: PositiveInt,
        probe_ttl_seconds: PositiveFloat,
        *,
        count_evictions: bool = False,
        invalidation: bool = False,
    ) -> None: ...
    def begin_namespace_metadata_probe(
        self, namespace: NamespaceId
    ) -> NonNegativeInt | None: ...
    def cancel_namespace_metadata_probe(
        self, namespace: NamespaceId, token: NonNegativeInt
    ) -> None: ...
    def registered_namespace_metadata(
        self, namespace: NamespaceId
    ) -> tuple[NonNegativeInt, NonNegativeInt] | None: ...
    def namespace_metadata_after_probe(
        self, namespace: NamespaceId, token: NonNegativeInt
    ) -> (
        tuple[
            NonNegativeInt,
            NonNegativeInt,
            tuple[NonNegativeInt, NonNegativeInt] | None,
        ]
        | None
    ): ...
    def assigned_slot(
        self, namespace: NamespaceId
    ) -> tuple[NonNegativeInt, NonNegativeInt] | None: ...
    def admit_identity_published(
        self,
        capture: LocalCapture,
        read_shape: object,
        encoded: bytes,
        identity_key: bytes,
        shape_key: bytes,
    ) -> AdmissionOutcome: ...
    def admit_namespace_published(
        self,
        capture: LocalCapture,
        discriminator: object,
        encoded: bytes,
        shape_key: bytes,
        *,
        find_source: FindSource | None = None,
    ) -> AdmissionOutcome: ...
    def admit_local(
        self,
        namespace: NamespaceId,
        slot: tuple[NonNegativeInt, NonNegativeInt],
        epoch: NonNegativeInt,
        incarnation: NonNegativeInt,
        token: tuple[NonNegativeInt, NonNegativeInt, NonNegativeInt],
        identity: object,
        shape: object,
        encoded: bytes,
        identity_key: bytes,
        shape_key: bytes,
        max_age_ns: PositiveInt,
    ) -> AdmissionOutcome | None: ...
    def touch(self, ring: SessionRing) -> None: ...
    def usage(self) -> tuple[NonNegativeInt, NonNegativeInt]: ...
