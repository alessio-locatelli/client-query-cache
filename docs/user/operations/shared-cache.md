# Share a cache across application workers

For workers that repeatedly read the same data, one application parent can start a `SharedCacheServer` and keep it alive until all workers stop. Its separate owner process holds the cached results and one change stream per active database. Each sync or asyncio worker still creates its own PyMongo client for misses, writes and direct reads. [Compare the two managers](../getting-started/choose-a-manager.md) before choosing this deployment.

## Supported deployment

Run the parent, cache owner and workers on one host. Check the [host and MongoDB requirements](../getting-started/installation.md#requirements) and [which workers may receive the connection](#security-and-monitoring).

## Startup and shutdown

### Who starts and stops the processes?

The application parent creates one `SharedCacheServer`, then starts the workers and gives them the cache server's connection. A process supervisor is the program that starts the application and can restart it after a crash. In this setup, it manages the parent and workers as a group.

Run the [FastAPI and Granian example](../examples/fastapi-shared.md) to see this setup. Each worker opens its own PyMongo client and attaches to the shared cache.

The same ownership pattern works for background workers:

```python
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

from client_query_cache import SharedCacheServer


def worker(connection):
    from pymongo import MongoClient

    from client_query_cache import SharedCacheManager

    with (
        MongoClient("mongodb://localhost:27017", timeoutMS=5000) as client,
        SharedCacheManager(client, connection) as manager,
    ):
        return manager["catalogue"]["products"].find_one({"_id": "book"})


if __name__ == "__main__":
    with SharedCacheServer(
        "mongodb://localhost:27017",
        ("catalogue",),
        client_options={"timeoutMS": 5000},
    ) as cache_server:
        with ProcessPoolExecutor(
            max_workers=4, mp_context=get_context("spawn")
        ) as pool:
            print(list(pool.map(worker, (cache_server.connection,) * 4)))
```

This small program demonstrates ownership, not a guaranteed hit: the document must exist and initial reads can bypass while the stream starts. The web example verifies actual cross-process reuse.

An asyncio worker uses `async with AsyncMongoClient(...) as client, SharedCacheManager(client, connection) as manager` with the manager from `client_query_cache.asynchronous`. Alternatively, call `await SharedCacheManager.attach(client, connection)` and later `await manager.close()`. Construct and use that manager in one event loop.

Close managers before clients, stop workers, then close the server. Pass only `cache_server.connection` to workers. Clients, managers and server handles must not be reused after fork. Never start a server in each FastAPI lifespan: that produces independent caches. If the application parent cannot pass the same connection to every worker, use process-local managers.

Server close and restart wait for the owner process to exit. PyMongo's background thread shutdown can add roughly half a second to that wait. [MongoDB issue PYTHON-4877](https://jira.mongodb.org/browse/PYTHON-4877) · [Shutdown follow-up](https://github.com/alessio-locatelli/client-query-cache/issues/547)

To disable shared caching, follow [Rollback to plain PyMongo](../reference/api.md#rollback-to-plain-pymongo).

## Which reads share data?

Shared views support all six cached read methods. Check [which queries and options can use the cache](../reference/api.md#bypass-conditions) and the [additional restrictions for shared reads](../reference/shared-cache.md#worker-managers-and-reads).

If writes for some authors undo the benefit of caching other authors' feeds, consider [configuring selective invalidation on the parent server](../usage/selective-invalidation.md#configure-a-shared-cache).

## Collection names and capacity

`SharedCacheConfig.namespaces` limits the number of distinct database/collection pairs the owner can track across all workers. For example, if workers cache reads from `events_2026_10_17` and then `events_2026_10_18`, the two collections occupy two slots even if workers now read only the newer one. Evicting cached results leaves those slots occupied.

When every slot is occupied, reads of untracked collections go directly to MongoDB. Once the owner processes a tracked collection’s drop, another collection can use the freed slot.

To use one slot for many days of events, store the day in each document in a single `events` collection:

```json
[
  { "_id": "first-event", "day": "2026-10-17" },
  { "_id": "second-event", "day": "2026-10-18" }
]
```

Then `collection.find({"day": "2026-10-17"})` selects a day's events without creating a new collection. See the [shared-read contract](../reference/shared-cache.md#worker-managers-and-reads) for caching eligibility. MongoDB's [indexing guidance](https://www.mongodb.com/docs/manual/indexes/) explains when an index on the queried field helps.

Use the [SharedCacheConfig field reference](../reference/shared-cache.md#configuration) for memory and index sizing, and the [memory accounting reference](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/development/shared-cache.md#memory-outside-the-accounted-budget) when interpreting process measurements.

Connection capacity must cover each worker's control and request connections; synchronous request threads can need additional connections. If a needed connection cannot be opened, the read falls back to MongoDB with bounded retry cooldowns. Size the owner's MongoDB pool for one concurrent stream poll per active database, and worker pools for their own traffic. Precise native layout bounds and memory accounting are in the [maintainer reference](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/development/shared-cache.md).

## Consistency and recovery

For read-after-write and authorization decisions, follow the [consistency guidance](../usage/consistency.md).

If the owner stops receiving change-stream responses for a database, workers stop serving new cache hits for that database and query MongoDB with their own clients. A worker that detects a lost connection to the owner immediately stops using the cached data from that connection. When one of the owner's stream polls misses its [deadline](../reference/api.md#change-stream-await-time), the owner stops new hits for that database, clears its shared cached data and reopens the stream, even if the connection still appears open. Independently, workers stop serving new hits three seconds after the owner's last successful poll, which also covers an owner that cannot poll at all, for example while it is suspended. When polling resumes after such an expiry, the owner clears that database's shared cached data before hits resume, because changes made during the gap may not have been applied yet. A poll can succeed without returning any changes. These limits bound how long a stalled stream can serve new hits; they are not recovery times. There is no deadline for a particular write to invalidate a cached result.

During a temporary owner outage, workers retry attachment with bounded attempts and cooldowns. Reads through each worker’s client still depend on MongoDB availability and the client’s timeouts.

### Recover a worker group

On a supported Linux host, use a [process supervisor](#who-starts-and-stops-the-processes) to manage the application parent and its workers together. Shared caching has no automatic failover. Workers cannot take over as owner or switch to a cache on another host.

During recovery, keep sending traffic to the affected group if direct MongoDB reads can meet your latency and throughput requirements. Otherwise, stop routing production traffic to the group and verify cache hits with representative reads before restoring traffic. [Enable telemetry on the server](monitoring.md) to inspect [worker hit counts and owner snapshots](monitoring.md#shared-manager-diagnostics). Healthy change streams show that cache hits are possible. Use worker hit counts to confirm that they occur.

- **Owner exits while the parent is running.** Have the parent call [`cache_server.restart()`](../reference/shared-cache.md#server-and-connection) whether the workers are serving production traffic or waiting for recovery. The replacement starts with an empty cache at the same endpoint. Existing workers reconnect on later reads and fill it again. If the replacement owner fails to start, the restart closes the server. Check the [API failure reference](../reference/shared-cache.md#diagnostics-and-failures), resolve the cause, and replace the group as for parent loss.
- **Parent exits.** The owner stops. Have the supervisor stop any surviving workers from that group and launch a new application parent. The new parent starts its own server and distributes its new [private connection](#security-and-monitoring) to its replacement workers.
- **Roll out a replacement.** Start a new parent and worker group with their own cache. Check that the new group can handle traffic before routing requests to it. Stop sending new requests to the old group, let it finish the requests it already has, and follow the [shutdown order](#startup-and-shutdown). While both groups are running, budget for extra MongoDB reads as the new cache fills and for one change stream per active database in each owner. For example, 20 worker groups reading from the same database can open 20 streams for it, plus one for each overlapping replacement group that reads from it.

Run the parent, owner and workers of a group from one installed version of the package. Upgrade by rolling out a replacement group, not by replacing individual workers or restarting the owner after an in-place upgrade. A worker whose version uses a different shared-cache protocol than the owner raises `CacheConfigurationError` that names both protocol versions. This can happen when it first attaches, or during a read when it reconnects after an owner restart. Owners from 0.9.1 and earlier close the connection instead, and the worker bypasses the shared cache as if the owner were unavailable.

Each group is independent. For workloads that require shared cache state across hosts, compare [caching approaches](../getting-started/should-you-use-this.md#choose-the-caching-layer).

## Security and monitoring

Give `SharedCacheConnection` only to workers acting for the same application. A worker with the connection can read every cached value across the configured databases and submit values for other workers to use. Use separate caches for processes whose data or contributions must be isolated.

The owner and all workers must use the same MongoDB deployment and credentials with equivalent read access. The private Unix endpoint admits only processes running as the same operating-system user and requires the connection credential. Workers receive read-only mappings of cached data and submit new values through the owner. Never log or persist the connection.

One worker can serve users from several tenants. For each tenant-scoped request, authenticate the caller, check their access to the tenant and the requested operation, and keep the authorized tenant in the query. A tenant filter limits that query’s results. Even a separate collection per tenant cannot restrict what a worker holding the connection can read from the cache. See [freshness and authorization](../usage/consistency.md#freshness-and-authorization).

Use the [shared-manager monitoring guide](monitoring.md#shared-manager-diagnostics) to interpret worker statistics and the owner snapshot and to investigate low reuse. The [release workload measurements](../benchmarks/shared-cache.md) provide a comparison to reproduce for your application.
