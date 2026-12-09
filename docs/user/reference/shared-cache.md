# Shared cache API

Use this API to share cached query results across worker processes on one host. See [how to choose a manager](../getting-started/choose-a-manager.md) or run the [FastAPI example](../examples/fastapi-shared.md).

## Server and connection

```python
from client_query_cache import SharedCacheConfig, SharedCacheServer

with SharedCacheServer(
    mongodb_uri,
    ("catalogue",),
    config=SharedCacheConfig(budget_bytes=128 * 1024 * 1024),
    client_options={"timeoutMS": 5000},
) as cache_server:
    connection = cache_server.connection
    # Pass connection to workers and wait for them to finish within this block.
```

`SharedCacheServer(mongodb_uri, databases, *, config=SharedCacheConfig(), client_options=None, invalidation=None)` starts an owner process immediately. `databases` is a nonempty tuple of distinct, nonempty database names. `client_options` configures the owner's PyMongo client. Owner change streams use a fixed 100 ms maximum idle wait; the shared API exposes no await-time override.

`invalidation` configures [selective invalidation](api.md#selective-invalidation) for the whole shared cache. It accepts the same mapping from `(database, collection)` names to `SelectiveInvalidation` as a process-local `CacheManager`, with the same validation, and each database must also appear in `databases`; otherwise the constructor raises `CacheConfigurationError` before starting the owner. The server copies the policies at construction and keeps them across `restart()`. Workers inherit them from `connection`, so `SharedCacheManager` has no `invalidation` argument:

```python
from client_query_cache import SelectiveInvalidation, SharedCacheServer

with SharedCacheServer(
    mongodb_uri,
    ("blog",),
    invalidation={
        ("blog", "posts"): SelectiveInvalidation(
            insert_partition_field="author_id",
            update_dependencies_for_counts=True,
        )
    },
) as cache_server:
    connection = cache_server.connection
    # Pass connection to workers and wait for them to finish within this block.
```

The owner keeps one change stream per configured database for all workers, and a policy adds event data to that stream. Process-local managers each open their own streams, so each manager pays that cost separately.

`cache_server.connection` is a picklable `SharedCacheConnection` carrying the credentials to read and submit cached values across all configured databases. Check [which workers may receive it](../operations/shared-cache.md#security-and-monitoring) before passing it on.

`cache_server.restart()` replaces the shared cache owner process with an empty cache at the same endpoint. Attached workers reconnect lazily and warm again. `cache_server.close()` stops and reaps it; close is repeat-safe. Both must run in the creating parent. The parent must stop workers before closing the server. The server supports synchronous `with`, including for an asyncio application whose workers use async managers.

## Worker managers and reads

```python
from client_query_cache import SharedCacheManager

with SharedCacheManager(client, connection) as manager:
    products = manager.get_cached_collection(client["catalogue"]["products"])
    product = products.find_one({"_id": "book"})
```

For asyncio, import `SharedCacheManager` from `client_query_cache.asynchronous` and enter it with `async with`, or use `manager = await SharedCacheManager.attach(client, connection)`. Construct and use it in one running event loop. Call `await manager.close()` before closing its client. Cancellation is propagated after cleanup finishes.

Both variants provide `client`, `get_cached_collection(collection)`, `manager[database][collection]` and `close()`. `manager[database]` returns a `SharedCachedDatabase` view, and both paths return `SharedCachedCollection` views, with `.raw` for direct PyMongo operations. Import these view types from the same package as the manager to annotate injected dependencies. The supplied collection must belong to the worker's client; foreign-client collections raise `ValueError`. Creating several views is safe; retain one for repeated use. Closing a manager closes its attachments, leaving the client, other workers and server alive. Repeated closes are safe.

Shared views cache the six [cached read methods](api.md#cached-read-methods): deterministic `find_one`, `find`, single-collection `aggregate`, `count_documents`, `estimated_document_count` and `distinct`. Filters, projections, supported sorting and pagination remain part of the request; tenant and authorization predicates must stay intact. A lookup by a unique index can be cached, but writes anywhere in the collection invalidate it. Lookups that pin an exact `_id` can stay cached when another document changes.

First check [which queries and options can be cached](api.md#bypass-conditions). Shared caching additionally requires portable keys, the standard document class and no custom codec registry. Explicit collation and the collection's default collation must be simple (binary). Unsupported calls execute through PyMongo. These restrictions preserve the shared key and metadata contracts; they do not change native query results or errors.

After an ordinary collection replaces a time-series collection, a worker may briefly continue to bypass caching until it rechecks the collection type. Eligible reads can then warm the cache with the existing workers and owner.

`find()` returns a native cursor subclass immediately without issuing a query; await `aggregate()` with asyncio before consuming its cursor. Misses use native batching. Only complete, successful consumption can admit a cursor result; close abandoned cursors. Results exceeding `max_entry_bytes` are delivered completely without admission. Hit cursors own isolated snapshots through invalidation, eviction and manager closure. Clone and rewind start another execution using the current cache state. Explicit batching options and modifiers bypass caching as described in the API reference.

Use the raw collection for writes and administration. On a miss, an eligible read queries the primary with majority read concern. The worker may return the result before the owner has stored it, so even an immediate repeat can miss. By default, broader results invalidate on collection writes; a server `invalidation` policy can keep eligible `find()` and `count_documents()` results through writes that cannot affect them. Relevant schema changes still invalidate results. Shared consistency remains [eventual](../usage/consistency.md), including for authorization changes.

## Configuration

`SharedCacheConfig` configures the server, not individual workers. Capacity fields require positive built-in integers; booleans and numeric coercions are rejected with `CacheConfigurationError`.

| Field              | Default | Application meaning                                                                                |
| ------------------ | ------- | -------------------------------------------------------------------------------------------------- |
| `enable_telemetry` | `False` | Enables [monitoring](../operations/monitoring.md) for the owner and every worker                   |
| `budget_bytes`     | 64 MiB  | Accounted cached BSON across all configured databases and workers                                  |
| `max_entry_bytes`  | 1 MiB   | Largest encoded cached value; must not exceed the budget or arena                                  |
| `arena_bytes`      | 80 MiB  | Shared storage for encoded values, separate from the accounted budget                              |
| `slots`            | 65,536  | Shared index capacity; must be a supported power of two                                            |
| `namespaces`       | 1,024   | Maximum tracked database/collection pairs; drops free capacity and additional names bypass caching |
| `connections`      | 256     | Attachment and request connections across workers; at least two                                    |

The arena stores encoded documents. Increasing it adds storage headroom without increasing the accounted cache budget. An entry can fit the budget but fail publication because the index or arena is full. Reads still deliver their result; repeated reads may miss. See [collection-name examples and connection sizing guidance](../operations/shared-cache.md#collection-names-and-capacity) before increasing limits.

These settings do not cap RSS or total container memory. Native layout upper bounds are checked before allocation; their exact values and additional memory costs are in the [maintainer reference](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/development/shared-cache.md#native-capacity-limits).

## Diagnostics and failures

With [telemetry enabled](../operations/monitoring.md), `manager.snapshot()` returns worker-local `SharedCacheStatistics`, including bounded bypass reasons, synchronously in both APIs. `manager.owner_snapshot()` asks the owner for a `SharedOwnerSnapshot` of its capacity use, stream status and incarnation, or returns `None` when the owner does not answer; call it directly with the synchronous manager and `await` it with the asyncio manager. See [shared-manager diagnostics](../operations/monitoring.md#shared-manager-diagnostics) for fields, interpretation and telemetry.

Invalid credentials, malformed protocol replies and persistent endpoint permission failures remain errors. Invalid server configuration, failed owner startup or an owner's rejection of a worker from an [incompatible package version](../operations/shared-cache.md#recover-a-worker-group) raises `CacheConfigurationError`; use after close, inherited manager/server use or an incorrect asyncio loop raises `CacheClosedError`. PyMongo reads retain driver errors and timeouts. See [recovery and its progress-expiry safeguard](../operations/shared-cache.md#consistency-and-recovery).
