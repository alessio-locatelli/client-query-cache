# Changelog

<!--
This changelog is for users upgrading the PyPI package.
Before adding an entry, ask: "If this were the sole changelog entry, would
publishing a new package to PyPI be warranted?" If no, omit the entry.
Describe the final effect on package users once, without review history.
Exclude internal refactoring, CI,
development tooling, tests/coverage, documentation publishing, OpenSpec
completion, and coding-agent achievements. Put internal rationale in commit
bodies or OpenSpec.

Keep the `## Unreleased` heading in an HTML comment while it has no entries.
Remove the comment markers when adding the first eligible entry. When cutting
a release, rename the populated heading to the version and date and insert a
new commented-out `## Unreleased` heading above it.
-->

<!-- ## Unreleased -->

## [1.1.2] - 2026-12-25

### Bug fixes

- Reads of collections whose names start with `system.`, such as `system.profile` or `system.js`, bypass caching. MongoDB change streams do not report changes to these collections, so cached results previously stayed in place after writes to them. Process-local and shared managers count these bypasses under the new `system_collection` reason. See [bypass conditions](docs/user/reference/api.md#bypass-conditions).

## [1.1.1] - 2026-12-15

### Bug fixes

- A `CacheManager` no longer keeps serving cached results while its change stream silently stops receiving responses. When a stream poll misses its [deadline](docs/user/reference/api.md#change-stream-await-time), the manager stops cache hits for that database, clears its cached data and reopens the stream; reads go to MongoDB meanwhile. A `SharedCacheServer` owner applies the same handling, in addition to its [progress expiry](docs/user/operations/shared-cache.md#consistency-and-recovery). When polling resumes after a progress expiry, the owner now clears that database's shared cached data before hits resume, instead of serving results cached before the expiry. Stream polls no longer use the client's `timeoutMS` or `socketTimeoutMS`. See [consistency](docs/user/usage/consistency.md#how-long-a-cached-read-can-stay-stale).

## [1.1.0] - 2026-12-10

### Features

- `SharedCacheServer` accepts `invalidation`, the same per-collection `SelectiveInvalidation` policies as `CacheManager`. Workers inherit them from the connection and keep shared `find()` and `count_documents()` results cached across writes that the policies prove cannot affect them.

## [1.0.0] - 2026-12-08

Upgrades within `1.x` keep the documented public API compatible. See [versioning and compatibility](docs/user/reference/compatibility.md) for the public API and what each release may change.

Code that uses the `0.14` public API needs the changes listed under breaking changes.

### Breaking changes

- `CacheCoreConfig` is renamed to `CacheConfig`; update imports and `cache_config=CacheConfig(...)` arguments.
- `register_cache_metrics(meter, manager)` accepts only a process-local or shared manager, and its second parameter is named `manager`. Pass the manager instead of its cache core.
- `CacheManager.cache_core`, `CacheCore`, `ChangeStreamCoordinator` and `DatabaseStreamSupervisor` are no longer public. Use the manager's `snapshot()`, `stream_cost_snapshot()`, `stream_health_snapshot()` and `active_stream_cost_databases()` for diagnostics.
- `SharedCacheManager` no longer exposes `cache_core`, `endpoint`, `keys`, `local`, `observation` or `max_entry_bytes`. Use `snapshot()` and `owner_snapshot()` for diagnostics.
- Implementation modules have underscore names, such as `client_query_cache.synchronous._manager` and `client_query_cache._server`. Import public names from `client_query_cache`, `client_query_cache.synchronous`, `client_query_cache.asynchronous` or `client_query_cache.otel`. Logger names are unchanged.
- Shared database views no longer have a `shared` attribute. Use `manager`.
- `SharedCachedDatabase` and `SharedCachedCollection` are no longer subclasses of `CachedDatabase` and `CachedCollection`, because a shared view's manager is not a `CacheManager`. Code that accepts both kinds of view needs a union annotation, and `isinstance` checks against the process-local classes no longer match shared views.
- `UnsupportedCacheRequestError` is no longer exported. Cached reads do not raise it: a read whose key cannot be cached runs through PyMongo and records an `uncanonicalizable_key` bypass.
- `CacheSnapshot.entry_count` now includes unique-key aliases, so it can be compared directly with `max_entries`, and `alias_count` is removed.
- `BypassReason.UNSPECIFIED` is removed. Cached reads never recorded it; every bypass names a specific reason.
- `CacheSnapshot.retention_declines`, `RetentionDeclineCount`, `RetentionDeclineReason` and `RetentionRecordKind` are replaced by the `key_size_declines` and `entry_capacity_declines` counters.
- `CacheSnapshot.lifecycle`, `max_entry_bytes` and `max_key_bytes` are removed. A cached read after close raises `CacheClosedError`, but local diagnostics such as `snapshot()` still work after close. `oversized_bypasses` and the decline counters show the effect of the per-entry limits.
- `StreamCostSnapshot` now contains only `database`, `stream_polls`, `logical_event_bytes` and `invalidations`. Use the `client_query_cache.stream.invalidation_lag` OpenTelemetry gauge for invalidation lag, and `CacheSnapshot.used_bytes` for resident bytes.
- `reset_stream_cost_statistics()` and `CacheConfig.lag_capture_window_config` are removed. Stream-cost counters are cumulative; subtract an earlier snapshot to measure an interval. Invalidation-lag percentiles use each database's most recent 1,000 samples.

### Features

- `SharedCachedDatabase` is exported from `client_query_cache` and `client_query_cache.asynchronous`, so applications can annotate the database views that `SharedCacheManager[database]` returns. A shared view's `manager` and `database` properties, its `[name]` lookups and its attribute access report the shared types.

### Bug fixes

- A shared-cache worker and owner from package versions with different shared-cache protocols no longer attach to each other. The owner rejects the worker, which raises `CacheConfigurationError` naming both protocol versions when it attaches, or during a read when it reconnects. Run the parent, owner and workers of a group from one version and upgrade by [rolling out a replacement group](https://alessio-locatelli.github.io/client-query-cache/operations/shared-cache/#recover-a-worker-group). Owners from 0.9.1 and earlier close the connection instead, and workers bypass the shared cache as if the owner were unavailable.
- A shared view's `estimated_document_count()` no longer raises an error when the collection's codec options include an unhashable `tzinfo`. The read runs through PyMongo and records an `uncanonicalizable_key` bypass, as process-local views already did.

### Performance

- Minor performance improvements to cached read preparation, shared-cache owner startup, and connection cleanup.
- Results that a worker reads just before it closes its `SharedCacheManager` now reach the shared cache, so short-lived workers also warm it for the others.
- With `enable_telemetry=True`, the shared-cache owner and its workers no longer collect diagnostics that neither `snapshot()` nor `owner_snapshot()` reports, and the owner's change streams no longer request event timestamps, which reduces the bytes they transfer.

## [0.14.3] - 2026-11-26

### Bug fixes

- An unexpected error in a change-stream worker no longer leaves stale cache entries in service. The error is logged with the database name, cache reads for that database bypass while its cached data is cleared, and caching resumes once the stream reopens.

## [0.14.2] - 2026-11-22

No significant changes.

## [0.14.1] - 2026-11-19

### Performance

- Reduce CPU spent looking up and publishing shared-cache entries, encoding uncached `find()` cache keys, and admitting process-local entries.

## [0.14.0] - 2026-11-10

### Breaking changes

- Diagnostic collection is disabled by default. Set `enable_telemetry=True` on `CacheCoreConfig` or the server's `SharedCacheConfig` to use snapshots, stream-cost inspection and reset, or OpenTelemetry registration. Disabled diagnostics raise `CacheConfigurationError`.

### Features

- Added per-collection `SelectiveInvalidation` policies to sync and asyncio process-local `CacheManager` constructors. Eligible `find()` and `count_documents()` results can survive unrelated inserts, and counts can survive unrelated-field updates. See [configuration and trade-offs](docs/user/usage/selective-invalidation.md).

## [0.13.0] - 2026-11-06

### Breaking changes

- `SharedCacheStatistics.bypasses` no longer includes oversized results, which `oversized_bypasses` now reports separately, matching `CacheSnapshot`. Constructing `SharedCacheStatistics` now requires `oversized_bypasses` and `bypass_reasons`.

### Features

- Added shared-cache diagnostics. `SharedCacheManager.snapshot()` reports bounded bypass reasons, and the new `owner_snapshot()` (awaitable with asyncio) reports owner capacity use, per-database stream status, owner incarnation and uptime, or `None` when the owner does not answer. `register_cache_metrics` now accepts shared managers and exports their worker-local counters.

## [0.12.0] - 2026-11-05

### Breaking changes

- Renamed `CacheCoreConfig.shared_budget_bytes` and `CacheSnapshot.shared_budget_bytes` to `budget_bytes`, without a compatibility alias. Updated configuration keywords and snapshot access; the budget continues to bound stored BSON across one manager's collections.

### Features

- Added optional `max_entries` and `max_key_bytes` safeguards for process-local cache retention, with separate admission-decline observations.

### Performance

- Reduced CPU and latency for cached `find()` and `find_one()` hits, key preparation, admissions and change-event invalidation in the published wheels, which are now built with profile-guided and link-time optimization.

## [0.11.0] - 2026-11-01

### Performance

- Reduce CPU and latency for cached `find()` and `find_one()` reads in process-local and shared caches, especially `find_one()` filters on fields other than `_id`, including long `$in` lists.
- Reduce CPU and latency for process-local `find()` cache misses that cache large results.
- Reduce shared-cache owner CPU for admitting cache misses.

## [0.10.0] - 2026-10-28

### Features

- Support process-local and shared caching on Linux ARM64 with glibc 2.28+.

### Performance

- Reduce CPU spent preparing shared `find()` queries.
- Reduce CPU overhead for process-local cached reads and memory use for caches containing many small results.

## [0.9.1] - 2026-10-24

### Bug fixes

Fix shared-cache memory growth under slow owners, cache-capacity exhaustion as document sizes change, and resource leaks or descriptor corruption during shutdown and fork.

## [0.9.0] - 2026-10-18

### Features

- Share eligible filtered reads, cursor results, aggregations, counts and distinct values across sync and asyncio workers with `SharedCacheManager`.

### Performance

- Reduce CPU and latency overhead for `find()` cache misses.

## [0.8.1] - 2026-10-17

### Performance

- Reduce CPU overhead for cache misses and reads by `_id`.

## [0.8.0] - 2026-10-15

### Features

- Share cached `find_one()` reads by `_id` and database change streams across sync and asyncio workers on one host with `SharedCacheServer` and `SharedCacheManager`. Each worker with the connection can [read and supply values for the whole cache](docs/user/operations/shared-cache.md#security-and-monitoring). The server owns startup, shutdown and restart; workers retain their own PyMongo clients and fall back to direct reads during owner outages.
- **Breaking:** The distribution includes a Rust native module. Wheels support CPython 3.14+ on Linux x86-64 with glibc 2.28+; shared caching requires Linux 5.1+ with `memfd` sealing. Source builds require Rust and Cargo. Free-threaded Python and other platforms are outside this release's supported contract.

## [0.7.0] - 2026-10-11

### Bug fixes

- A cached `find_one()` by `_id` no longer keeps returning an outdated document after writes to a matching document whose stored `_id` is a numerically equal decimal, such as `Decimal128("1")` for a read by `1`, including inside an embedded `_id` document.
- Cache budgets and lag-window counts reject non-integer values, including NaN, infinities, booleans, and integer subclasses, with `CacheConfigurationError` at configuration construction.
- MongoDB Search, Vector Search, and `$listSearchIndexes` aggregations through cached views run with the caller's read concern instead of failing.
- `$near`, `$nearSphere`, and `$geoNear` reads, reads that reference `$$USER_ROLES`, and `find_one()` and `find()` projections that use `$rand`, `$function`, `$$NOW`, or `$$CLUSTER_TIME` bypass the cache, so they no longer return results that index changes, role changes, or the first execution left stale.

### Performance

- Cached results cost less process memory and CPU: about 210 fewer bytes for each document cached by `_id`, and for other cached results about 70 fewer bytes plus a more compact cache key, for example about 440 fewer bytes for a result cached by a one-field filter and about 950 fewer with a 48-value `$in` filter. Building those cache keys on each read takes about 25–55% less CPU.

### Features

- Cached `find_one()` filters that pin `_id` to an exact value under simple collation now retain their result after writes to other documents, including filters with additional predicates such as `customer_id`.
- **Breaking:** Rename `StreamHealthSnapshot.database_name` to `requested_database_name`. It holds the name you passed to `stream_health_snapshot()`, which is not validated, so while the manager is open an empty or unknown name reports `not_started`.

## [0.6.0] - 2026-10-09

### Bug fixes

- The first `find_one()` whose filter matches a unique index records one cache miss instead of two in manager snapshots and OpenTelemetry metrics, in synchronous and asyncio managers.

## [0.5.0] - 2026-10-08

### Features

- Allow installation on every Python 3.14 patch release.

### Bug fixes

- Failed change-stream startups retry on later reads with a bounded cooldown. Starting one database's stream allows other databases to activate or use their caches; competing reads for the starting database run uncached.
- Manager shutdown waits for pending stream startup and cleanup. Async shutdown releases its resources before propagating cancellation, including repeated cancellation requests.

## [0.4.0] - 2026-10-07

### Features

- **Breaking:** Rename `CacheManager.cached(collection)` to `CacheManager.get_cached_collection(collection)` in synchronous and asyncio managers.
- **Breaking:** Remove `CacheManager.ensure_cache_eligible` and make `cache_ineligibility_reason`, `default_collation_for`, and `unique_keys_for` private.

## [0.3.0] - 2026-10-06

### Bug fixes

- Cached `count_documents()` preserves explicit options and native PyMongo/MongoDB errors in synchronous and asyncio views. Omitted `skip` and `skip=0` share cached counts.
- Reads inside PyMongo `session.bind()` contexts bypass caching in synchronous and asyncio views, preserving transaction visibility and native session validation. Reads also bypass caching when their session cannot be determined.

### Features

- Cached `find()` reuses results across top-level permutations of ordinary scalar equality predicates in synchronous and asyncio views.
- **Breaking:** Cached `find()` and `aggregate()` return native PyMongo cursor subclasses. Call asyncio `find()` without `await` and consume results through the cursor.
- Streaming reads populate the cache only after full consumption and within configured cache limits. Requests with cursor-only options execute through PyMongo without caching.

### Improved documentation

- Add guides for the latest release and development branch, including tutorials, integration examples, and local replica-set setup.

## [0.2.0] - 2026-10-02

### Features

- Export `CacheConfigurationError`, `CacheClosedError`, `UnsupportedCacheRequestError`, and their `CacheError` base class from `client_query_cache`.
- Add manager snapshots for cache statistics, bypass reasons, stream health, and stream costs. The optional OpenTelemetry integration accepts managers and exports a separate bypass-reason counter.
- `find_one()` caches deterministic filters and missing results, with explicit sorting and collation support in synchronous and asyncio views.
- **Breaking:** `CacheManager.cached(collection)` returns a cached read view of your own PyMongo collection. Call writes and other PyMongo methods on that collection or on `.raw`.

### Improved documentation

- Add searchable documentation with mobile navigation and light/dark themes.
- Runnable examples in `examples/` show how to add the cache to real MongoDB-backed libraries, starting with requests-cache.

## [0.1.0] - 2026-09-30

- Initial release of `client-query-cache`.
