# Deployment

This page covers `CacheManager`. For one cache shared by workers, follow [shared deployment](shared-cache.md). Start with [manager selection](../getting-started/choose-a-manager.md) if you are choosing between them.

Create a long-lived PyMongo client and manager inside each worker and reuse them across requests. The manager owns cached data and streams; your application owns the client's credentials, TLS, pools and timeouts. Close the manager before the client, using `with` or `async with`. Never inherit a client or manager from a pre-fork parent.

Use direct reads where freshness is required; [invalidation is asynchronous](../usage/consistency.md). The [catalogue rollout example](../examples/fastapi.md#feature-flagged-rollout) selects direct or cached content reads at application startup and demonstrates rollback.

## Retry and error handling

Initial reads start one stream per database. Concurrent reads for the same database bypass while startup is pending; other databases operate independently. Failed startup logs a warning and subsequent reads retry after a jittered exponential cooldown, starting near 100 ms and capped at 30 seconds. Idle databases do not retry startup in the background. Correcting permissions or topology can therefore restore caching on later reads without replacing the manager.

Established streams reconnect automatically with capped backoff. Reads and admissions bypass during reconnection. If MongoDB can no longer resume from the saved position, the affected database's cache is cleared before the stream reopens. If a stream poll misses its [deadline](../reference/api.md#change-stream-await-time), the manager logs a warning with the database name, clears that database's cache and reopens the stream from the current position, because it cannot tell which changes it missed. If the stream worker hits an unexpected internal error, it logs the error with the database name, clears that database's cache, and reopens the stream from the current position; health reports `reconnecting` meanwhile. See [health diagnostics](monitoring.md#bypass-reasons-and-stream-health) and the [permission recovery exercise](permission-recovery.md).

Bypassing still executes a MongoDB operation: database outages and driver errors can reach callers. Ineligible requests use native PyMongo behavior; invalid configuration and manager misuse raise the [documented errors](../reference/api.md#errors). Configure driver timeouts for your request and shutdown policy.

## Security

The process-local cache uses your client's connections and credentials, and stores values in application memory. It creates no listening endpoint. Anyone able to inspect process memory can read cached documents. The separate [shared-cache security model](shared-cache.md#security-and-monitoring) includes a private Unix endpoint and access to all configured databases.

Plan access changes using the [freshness and authorization guidance](../usage/consistency.md#freshness-and-authorization), and keep permission checks outside cached content retrieval.

## Connection-pool behavior

Each active cached database has one change-stream cursor. Its periodic `getMore` calls borrow connections from the client's pool for the duration of each call. Size `maxPoolSize` for one concurrent long poll per active database plus application reads and writes. The manager leaves client pool settings unchanged.

## Recovery behavior

Databases recover independently. Only healthy streams permit caching; healthy status does not promise catch-up to an independent writer's latest event.

Closing a manager first disables caching, then waits for pending startup and stream cleanup. Async `close()` finishes cleanup before propagating cancellation; concurrent closes join the same shutdown. Driver I/O can delay completion, so configure client timeouts. The manager never closes your client.

## Capacity estimation

Choose `budget_bytes` for the total size of encoded BSON results across one manager’s databases and collections, and `max_entry_bytes` for the largest result worth storing. Allow extra process or container memory for query keys, bookkeeping, active cursors and documents your application still holds.

For workloads with many small results or large query filters, enable the optional retention safeguards:

```python
cache_config = CacheConfig(
    budget_bytes=64 * 1024 * 1024,
    max_entries=50_000,
    max_key_bytes=16 * 1024,
)
```

Measure the effect of both limits with representative queries. In the [long-filter workload](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/development/reports/process-memory/summary.md#memory-protection-on-the-issue-337-workload), 50,000 entries still held about 210 MiB. Setting `max_key_bytes` below the filters’ size prevented those results from being stored.

A unique-key lookup can store a document by `_id` and an **alias** that maps the unique key to that `_id`. The alias uses an additional slot, and the snapshot's `entry_count` includes it, so compare `entry_count` directly with `max_entries`. Growing `key_size_declines` or `entry_capacity_declines` with a low hit rate suggests that a limit is too restrictive. See [how entries and keys count toward the limits](../reference/api.md#optional-retention-limits).

Size `max_namespaces` for all distinct database/collection pairs the manager needs to track. A tracked collection keeps its slot even when reads stop or its last cached result is evicted. While every slot is occupied, reads of untracked collections go directly to MongoDB. Processing a collection drop frees its slot. See [process-local configuration](../reference/api.md#configuration).

### Memory beyond the cache budget

On 2026-12-14, 64,001 cached 59-byte results added about 38 MiB of process
memory with short filters and 262 MiB with long filters, while holding only 3.6 MiB
of BSON: about 10 and 73 times the charged bytes. The [measurement](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/development/reports/documentation-evidence/2026-12/summary.md#process-memory)
identifies the revision, environment and workload. These figures illustrate the
effect of entry shape; your entries' shape determines your ratio.

Compare hit rate and peak memory as you adjust the limits. Close cursors you stop reading. A cursor fetching a result can hold data outside the stored cache budget.

Freed allocations may remain mapped for reuse after eviction or manager close.
Size memory limits for observed peaks and repeated workload cycles, not only
current charged bytes. The [memory report](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/development/reports/process-memory/summary.md)
distinguishes allocator retention from live ownership and describes reproduction.

Monitor [cache outcomes and stream health](monitoring.md) alongside your application workload. Use the [benchmark guide](../benchmarks/index.md) to decide what to measure before deployment.

### Worked worker estimate

Suppose four workers each use one manager, actively cache two databases, and have a 32 MiB `budget_bytes` setting. Together they can store up to 128 MiB of BSON and open eight database change streams. The budget is shared by the two databases within each worker; it is not 32 MiB per database. Size each client's pool for two concurrent stream polls alongside that worker's ordinary database traffic.

Application baseline memory, retained responses and concurrent miss captures come on top of those budgets. Use measured per-worker peaks to set container limits; result size alone cannot predict that memory.

For an economic comparison, measure the application's change in CPU, memory, and database usage at the same request rate, then apply your provider's prices. [What caching costs](../benchmarks/index.md#what-caching-costs) explains which resources a plan may charge for. Read/write ratio and document size alone cannot predict the hit rate or savings.

## Multi-worker servers

Gunicorn, Uvicorn and Granian can run independent `CacheManager` instances in worker lifespans. The [FastAPI catalogue launcher](../examples/fastapi.md#running-several-workers) demonstrates this under Uvicorn. Every worker warms and retains its own data, so account for the worker count when setting budgets.

With frequent writes, independent caches can reduce read latency while increasing MongoDB CPU: every worker consumes each event and may refetch the same invalidated document. In the [concurrent-write measurements](../benchmarks/index.md#multiple-workers-with-concurrent-writes), caching cut MongoDB CPU by 35% with one worker and raised it by 21% with four. Measure application and database CPU at the same request rate.

<a id="shared-identity-reads"></a>

### Share collection reads across workers

If workers on the same host repeat the same queries and [may share all cached data](shared-cache.md#security-and-monitoring), consider [shared caching](shared-cache.md) and the [Granian example](../examples/fastapi-shared.md). One server avoids duplicate stored values and streams. Compare the [public measurements](../benchmarks/shared-cache.md) before changing managers.
