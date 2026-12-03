# Choose a cache manager

Start with **`CacheManager`**. For example, Uvicorn can start four worker processes to serve requests for the same FastAPI application. At startup, each worker creates its own PyMongo client and manager. When a request for a product reaches a different worker, that worker can fetch the product again even if the first one has already cached it. Each manager owns an independent cache, so all four can store a copy and open a change stream for the products database. See the [FastAPI catalogue running under Uvicorn](../examples/fastapi.md#running-several-workers).

Consider **`SharedCacheManager`** when requests on different workers often repeat the same reads. A worker can then reuse a product fetched by any of the others, and the four workers share one stream for the database. If each worker reads different products, there is less opportunity for reuse.

Sharing requires one host and a parent that outlives the workers. The parent starts one `SharedCacheServer`, which launches a separate cache owner process, and passes its connection to each worker. Each worker creates its own client and shared manager. Only share the connection if every worker may read and supply values for the whole cache. The application still authorizes each caller’s access to tenant data. Check the [shared deployment requirements](../operations/shared-cache.md#supported-deployment) before choosing this setup.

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
