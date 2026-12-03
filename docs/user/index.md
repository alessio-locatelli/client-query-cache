# client-query-cache

client-query-cache provides client-side query caching for PyMongo, with synchronous and asyncio APIs. In read-heavy applications, serving repeated queries from memory can reduce latency and traffic to MongoDB. MongoDB change streams automatically invalidate affected results after writes.

Use `CacheManager` within one process or `SharedCacheManager` for a Rust-backed native cache across [same-host workers that can safely share data](operations/shared-cache.md#security-and-monitoring). To add process-local caching, start with your existing `MongoClient`.

```python
from client_query_cache import CacheManager

products = client["shop"]["products"]

with CacheManager(client) as manager:
    cached_products = manager.get_cached_collection(products)
    product = cached_products.find_one({"_id": "book"})
    same_product = cached_products.find_one({"_id": "book"})
```

The second lookup can reuse the first result. Keep `products` for writes, administration and reads you want MongoDB to execute. The cached view supports [six read methods](usage/cached-reads.md#read-methods) and sends calls with unsupported query options through PyMongo. In a service, create the manager at startup, reuse it across requests, and close it before the client at shutdown.

With shared caching, workers can reuse the same stored result and one change stream per active database. The cache owner adds memory overhead, and storing results on a miss adds work. [Compare warm and cold reads](benchmarks/shared-cache.md).

**When data changes**, MongoDB sends a notification on a change stream. If another client edits the book, a cached read can still return the old description until the manager processes that notification and removes the stored result. There is no fixed expiry time or guaranteed maximum delay. For a read that must see your write, use the [direct PyMongo session example](usage/consistency.md#read-after-write).

## Install and start

Caching requires standard (GIL-enabled) CPython 3.14+, PyMongo 4.18.1+, Linux x86-64 or ARM64 with glibc 2.28+, and a MongoDB 8.0+ replica set or sharded cluster. Check the [database permissions and installation instructions](getting-started/installation.md#requirements), then try the [synchronous](getting-started/synchronous.md) or [asyncio](getting-started/asyncio.md) quick start.

Only share a cache connection among workers using the same MongoDB deployment and credentials with equivalent read access. Every holder can read all shared values and submit values for caching, even across tenant-specific collections. Authorize the caller before looking up tenant data. [Compare the two managers](getting-started/choose-a-manager.md).

## Operate the application

- [Decide which reads to cache](getting-started/should-you-use-this.md) using [examples from travel, retail, logistics and reporting](use-cases.md).
- [Check which queries can be cached](reference/api.md#bypass-conditions) or [verify cache hits in a running application](usage/eligibility.md).
- [Deploy and size the cache](operations/index.md) and [monitor hits and misses](operations/monitoring.md).
- [Run a web application or adapter](examples/index.md), including [FastAPI with shared workers](examples/fastapi-shared.md).
