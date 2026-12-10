# Proposal

## Why

Shared `find()` and `count_documents()` results are unpublished after every write to their collection, so write churn that cannot affect them drops shared hit rates to 0.5–7.9%. The [registered ceiling measurements](../../../../docs/development/reports/shared-worker-cache/selective-invalidation/results.md) for [issue #339](https://github.com/alessio-locatelli/client-query-cache/issues/339) show that both process-local selective-invalidation policies keep every hot result cached and that a shared cache without these invalidations, which excludes the policies' shared-owner costs, uses 16–30% of the conservative shared CPU. This upper bound justifies implementing the policies for shared deployments, and the report's production acceptance criteria decide whether each ships.

## What Changes

- `SharedCacheServer` accepts the same optional `invalidation` mapping of `(database, collection)` names to `SelectiveInvalidation` that process-local `CacheManager` constructors accept. The owner snapshots it at startup and keeps it across `restart()`; attached workers receive it through the connection.
- Configured shared `find()` and `count_documents()` results survive writes that the existing insert-partition and count-dependency proofs show cannot affect them. All other proof eligibility, fallback and composition rules are those of the process-local policies.
- Configured databases use the existing projected change-stream pipeline in the owner's single stream per database.
- Policies naming a database that the server does not cache are rejected.
- `SharedCacheManager` still exposes no policy configuration.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `selective-invalidation`: policies become owner startup configuration for shared caches, with the same proofs and bounds applying across workers.
- `shared-cache-benchmarking`: the research publication requirement admits proved-unaffected writes for configured collections.

## Impact

- Python: `_server.py`, `_shared/coordinator.py`, `_shared/attachment.py`, `_shared/adapters.py`, `_core/selective_invalidation.py`.
- Native: `src/shared-index/src/local_cache.rs` and `local_cache/shared.rs`.
- Tests: `tests/shared_cache/`, `tests/core/test_selective_invalidation.py`, native unit tests.
- Documentation: shared-cache API reference and deployment guide, selective-invalidation guide, `docs/development/selective-invalidation.md`, `docs/development/shared-cache.md`, the evaluation report, `context7.json` and `CHANGELOG.md`.
