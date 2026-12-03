# Choose a cache manager

Imagine a FastAPI application with four worker processes reading the same products database. Start with **`CacheManager`** unless workers need to reuse each other’s results. Each worker creates its own PyMongo client and manager. When all four cache the same query, they can store four copies of the result and open four change streams for that database. Each manager owns an independent cache, even if two managers run in one process.

Consider **`SharedCacheManager`** if those workers run on one host under a parent that outlives them. The owner and workers must use the same MongoDB deployment and credentials with equivalent read access. Give the shared connection only to workers that may read every shared value and submit values for the others to use. Tenant-specific collection names do not isolate workers. Check the [host requirements](installation.md#requirements) and [connection security requirements](../operations/shared-cache.md#security-and-monitoring).

In the four-worker application, the parent creates one `SharedCacheServer`, which starts a separate cache owner process. The parent gives the same connection to all four workers. Each creates its own PyMongo client and shared manager. They can now reuse one stored result and the owner’s one change stream for the products database. Starting a server in each worker would give each its own cache again.

For a tenant-scoped order, authorize the caller first, then use that tenant in the query, for example `find_one({"_id": order_id, "tenant_id": tenant_id})`. The same check applies whichever worker handles the request.

<a id="why-two-managers"></a>

## Manager comparison

| Decision                   | Process-local                                                                                                                               | Shared                                                                                                                                                                                                                            |
| -------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Which queries can I cache? | [Six read methods](../reference/api.md#cached-read-methods) subject to the [query and option rules](../reference/api.md#bypass-conditions). | The same methods with [additional restrictions on keys, decoding and collation](../reference/shared-cache.md#worker-managers-and-reads).                                                                                          |
| What do I need to measure? | Each worker fetches and stores its own results.                                                                                             | Workers can avoid duplicate reads and storage. The owner uses memory, and fetching and storing results on misses adds work. [Compare measurements](../benchmarks/shared-cache.md) for your read mix, worker count and write rate. |
| How do I monitor it?       | [Cache counters and stream health](../operations/monitoring.md#observability) per manager.                                                  | [Counters per worker and a snapshot of the owner](../operations/monitoring.md#shared-manager-diagnostics).                                                                                                                        |
| How do I shut it down?     | Close each manager before its client.                                                                                                       | Close the managers before their clients. Stop the workers, then close the server in the parent.                                                                                                                                   |

Both modes have synchronous and asyncio APIs and the same [freshness limitations](../usage/consistency.md). Import the synchronous manager from `client_query_cache` or the asyncio manager from `client_query_cache.asynchronous`.

## Next step

- For process-local caching, follow the [synchronous](synchronous.md) or [asyncio](asyncio.md) tutorial, then run the [compact FastAPI application](../examples/fastapi-minimal.md).
- For sharing, run the [FastAPI and Granian example](../examples/fastapi-shared.md), then follow the [shared deployment guide](../operations/shared-cache.md).
- If your workers cannot share a parent and host, use independent managers or an application-level external cache. There is no cross-host shared-cache service or automatic owner election.
