# Consistency

Suppose a client caches a product description and another client updates it in MongoDB. Until the cache processes the write notification from MongoDB's change stream, a cached read can return the old description, even after the write succeeds. Processing the notification removes the affected result. This is **invalidation**. The next eligible read can fetch the product again, and later reads can reuse the newly cached result.

In a measurement where a synchronous reader paused about a millisecond between reads, the last read that returned the old value ended at most half a millisecond after the writer's acknowledgement on a local replica set. Over a 60 ms network round trip, it ended at most 11 ms after the acknowledgement with process-local managers and 87 ms with shared ones. Busy threads and stalled streams made it longer; see [how long a cached read can stay stale](#how-long-a-cached-read-can-stay-stale). Neither manager guarantees a maximum delay or provides a way to wait for a particular write to invalidate cached results. Entries have no fixed expiry time (TTL). Change events invalidate affected entries and capacity limits can evict them. There is no public call to invalidate selected entries.

Eligible misses use primary, majority reads, including when read concern is unspecified. Direct PyMongo reads use the collection's chosen concern, normally the deployment default. Reading at majority concern keeps data that could roll back out of the cache. A hit can still return an old value. See [read profiles and bypass conditions](../reference/api.md#bypass-conditions).

## How long a cached read can stay stale

A read is stale when it starts after the writer receives MongoDB's acknowledgement and still returns the previous value. A synchronous reader polled one document, pausing 1 ms between reads, while a writer changed it with majority write concern; each table cell gives the share of writes followed by at least one stale read and, for those writes, when the last stale read ended after the acknowledgement. Reads were roughly 1.1 ms apart, so the old value could have remained somewhat longer than shown. The asyncio managers were not measured. The [staleness measurements](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/development/reports/documentation-evidence/2026-12/summary.md#staleness-after-an-acknowledged-write) record the revision, environment and limits.

| Deployment                                | Process-local manager                         | Shared manager                                 |
| ----------------------------------------- | --------------------------------------------- | ---------------------------------------------- |
| Local replica set, 1,000 writes           | 9% of writes, median 0.10 ms, longest 0.37 ms | 19% of writes, median 0.14 ms, longest 0.49 ms |
| MongoDB Atlas M0, ~60 ms away, 600 writes | 1.7% of writes, median 0.19 ms, longest 11 ms | 51% of writes, median 48 ms, longest 87 ms     |

The shared difference over the network is consistent with the owner's short [fixed stream wait](../reference/shared-cache.md#server-and-connection): each empty response takes a round trip before the next request reaches the server, and a change that commits in that gap waits for it. The process-local default waits longer, so such gaps are rarer; see [change-stream await time](../reference/api.md#change-stream-await-time). Percentages count writes whose cached value was confirmed before the write.

**Busy Python threads delay process-local invalidation.** The stream of a process-local manager runs in a thread of your process and needs Python's global interpreter lock (GIL) to process an event. When a reader thread ran cached reads back to back without pausing, every write was followed by stale reads for a median of 16 ms and at most 43 ms on the local replica set. The shared owner runs in its own process and stayed under 0.5 ms in the same test. CPU-bound threads in a web worker can have the same effect.

**A stalled change stream serves hits until a poll deadline.** When a network path keeps its connections open but stops delivering data, the stream receives no error. Each manager therefore gives every change-stream poll a [deadline](../reference/api.md#change-stream-await-time). When a poll misses it, the manager stops serving hits for that database, clears its cached data and reopens the stream; reads go to MongoDB meanwhile, and the first reads after recovery are misses. In the [stall measurements](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/development/reports/stream-stall/summary.md) with the default `max_await_time_ms`, process-local hits stopped 3.0–3.1 s after a stall began and shared hits 2.0–2.2 s after it, whether every connection of the client stalled or only the stream's. When only the stream's connections stalled, reads after hits stopped returned current data within milliseconds, and caching resumed within 0.1 s after the stall ended without serving results cached before it. When every connection of a process-local manager's client stalled, its reads stalled too and failed after PyMongo's timeouts. The deadline limits how long a stalled stream serves hits, not how stale a result can be: it does not bound how long a write takes to reach the cache while polls keep succeeding, how old an entry is, how long received events take to process, or the contents of a [cursor snapshot](#cursor-snapshots). Nor is it a recovery time: reopening the stream depends on MongoDB and your client's timeout settings.

These are observations of specific deployments, not a maximum. To watch the delay in production, use the [invalidation-lag gauge](../operations/monitoring.md#opentelemetry-metrics), which measures the time from the server's commit to the cache's invalidation.

## Read after write

Read through PyMongo when an operation must observe a preceding write, with the session and concerns appropriate to the application. For example, on a supported replica set:

```python
from pymongo.read_concern import ReadConcern
from pymongo.write_concern import WriteConcern

consistent_products = collection.with_options(
    read_concern=ReadConcern("majority"), write_concern=WriteConcern(w="majority")
)
with client.start_session(causal_consistency=True) as session:
    consistent_products.update_one(
        {"_id": "book"}, {"$set": {"price": 12}}, session=session
    )
    current_product = consistent_products.find_one({"_id": "book"}, session=session)
```

The [FastAPI examples](../examples/index.md) show direct write responses alongside cached content reads. Passing a session to a cached view, or reading inside `session.bind()`, bypasses caching, including in transactions. Passing `session=None` inside a bound context still uses the bound session. If the driver cannot determine the effective session, the cache bypasses. See [PyMongo sessions](https://pymongo.readthedocs.io/en/stable/api/pymongo/client_session.html#pymongo.client_session.ClientSession.bind).

Direct and session-bound reads do not populate or refresh cached entries and do not synchronize other managers. A successful direct response therefore does not make a subsequent cached GET current.

## Manager isolation

Each **process-local `CacheManager`** owns an independent cache and streams. Even managers in the same process warm independently and can process an event at different times.

**`SharedCacheManager` workers attached to the same server** reuse stored values and the owner's stream progress. Separate servers remain independent. Sharing removes duplicate cache state, not the delay between MongoDB committing a write and the owner processing its event. See [manager selection](../getting-started/choose-a-manager.md).

While a stream is unavailable, reads bypass caching. If saved stream history is lost or a stream poll misses its deadline, the affected database's cached data is cleared before reopening. Shared workers also stop serving hits when the owner's [progress-expiry safeguard](../operations/shared-cache.md#consistency-and-recovery) fires, for example while the owner process is suspended; the owner clears that database's cached data before hits resume. A healthy stream or a shared hit does not establish that the latest write has arrived.

## Cursor snapshots

With either manager, a hit cursor keeps one isolated result snapshot after consumption starts. Later invalidation, stream interruption or manager closure does not replace its remaining documents. Start a new query for a new lookup. Miss results are admitted only after successful complete consumption and only if they remain valid. See [cached cursor contracts](../reference/api.md#cached-read-methods) and [shared reads](../reference/shared-cache.md#worker-managers-and-reads).

Hits skip server execution. They cannot reproduce fresh query errors, network errors or query effects; use `.raw` when execution itself matters.

## Restore a backup in place

Restoring a snapshot or file-system backup into the deployment a manager reads changes data without the change events that invalidate cached results. A manager that keeps running reconnects its stream to the restored deployment and can keep returning results cached before the restore until later writes invalidate them, which may never happen. A `mongorestore` run writes through MongoDB, so its changes invalidate cached results as usual.

Before serving reads that must reflect the restored data, replace the affected caches. Close each process-local `CacheManager` and create a new one, for example by restarting the workers. For a shared cache, have the parent call [`cache_server.restart()`](../operations/shared-cache.md#recover-a-worker-group). Both start with an empty cache.

## Freshness and authorization

When revocation must take effect immediately, check authorization before retrieving or returning cached content. Read policy directly through PyMongo with the read preference, read concern and session settings your application requires. Use direct reads for content that also requires current server-side access checks. See [shared security](../operations/shared-cache.md#security-and-monitoring) and [process-local security](../operations/deployment.md#security).

The [py-abac example](../examples/py-abac.md) demonstrates eventual policy invalidation, not immediate re-authorization. The [maintainer decision](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/development/decisions/defer-causal-invalidation-barrier.md) records the constraints on adding a public invalidation barrier.

### Rotate credentials or reduce read access

Credential and role changes leave existing cached documents in place. Replace the affected cache deployments when rotating MongoDB credentials or reducing read visibility:

1. Stop accepting affected cached reads. Drain or stop affected workers before serving under the new policy, and discard outstanding cached cursors. Copies already returned remain with their recipients.
2. Close affected managers, then close their MongoDB clients. In a shared deployment, stop all workers attached to the affected server before the parent closes the server. Retire its `SharedCacheConnection` along with it.
3. Create replacement MongoDB clients and managers with the intended credentials and read visibility before resuming traffic. For a shared cache, have the parent start a new `SharedCacheServer` with the intended credentials and database scope before creating the worker managers. Before distributing the new connection, check [which workers may hold it](../operations/shared-cache.md#security-and-monitoring) under the new access policy.

`cache_server.restart()` starts with an empty cache and reuses the server's MongoDB configuration and existing attachment credentials. Use a new server for the cutover. The [permission recovery exercise](../operations/permission-recovery.md) shows how an existing manager resumes caching when it gains change-stream access.
