# client-query-cache

client-query-cache provides client-side query caching for PyMongo, with synchronous and asyncio APIs. In read-heavy applications, serving repeated queries from memory can reduce latency and traffic to MongoDB. MongoDB change streams automatically invalidate affected results after writes.

Pass your existing `MongoClient` to `CacheManager` and get a cached view of the collection you already query.

```python
from client_query_cache import CacheManager

products = client["shop"]["products"]

with CacheManager(client) as manager:
    cached_products = manager.get_cached_collection(products)
    product = cached_products.find_one({"_id": "book"})
    same_product = cached_products.find_one({"_id": "book"})
```

The second lookup can reuse the first result. Keep `products` for writes, administration and reads you want MongoDB to execute. The cached view supports [six read methods](usage/cached-reads.md#read-methods) and sends calls with unsupported query options through PyMongo. In a service, create the manager at startup, reuse it across requests, and close it before the client at shutdown.

**When data changes**, MongoDB sends a notification on a change stream. If another client edits the book, a cached read can still return the old description until the manager processes that notification and removes the stored result. In [measurements](usage/consistency.md#how-long-a-cached-read-can-stay-stale), that took milliseconds on a healthy change stream, but there is no fixed expiry time or guaranteed maximum delay. For a read that must see your write, use the [direct PyMongo session example](usage/consistency.md#read-after-write).

## Install and start

Caching requires a supported MongoDB replica set or sharded cluster with database change-stream access. Check the [Python, PyMongo, platform, and database requirements](getting-started/installation.md#requirements), then try the [synchronous](getting-started/synchronous.md) or [asyncio](getting-started/asyncio.md) quick start.

## Operate the application

If different workers on one host often look up the same product, `SharedCacheManager` lets them reuse each other’s results through a Rust-backed native cache. [Compare the two managers](getting-started/choose-a-manager.md) for your workload and check the [shared deployment requirements](operations/shared-cache.md#supported-deployment).

- [Decide which reads to cache](getting-started/should-you-use-this.md) using [examples from travel, retail, logistics and reporting](use-cases.md).
- [Check which queries can be cached](reference/api.md#bypass-conditions) or [verify cache hits in a running application](usage/eligibility.md).
- [Deploy and size the cache](operations/index.md) and [monitor hits and misses](operations/monitoring.md).
- [Run an example application or adapter](examples/index.md).
