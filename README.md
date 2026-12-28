# Client-side query caching for PyMongo

[![PyPI](https://img.shields.io/pypi/v/client-query-cache)](https://pypi.org/project/client-query-cache/)
[![Supported Python versions](https://img.shields.io/pypi/pyversions/client-query-cache)](https://alessio-locatelli.github.io/client-query-cache/getting-started/installation/)
[![Coverage](https://img.shields.io/badge/coverage-100%25-brightgreen)](https://github.com/alessio-locatelli/client-query-cache/actions/workflows/test.yml)
[![Typing](https://img.shields.io/pypi/types/client-query-cache)](https://pypi.org/project/client-query-cache/)
[![SLSA Build Level 2](https://slsa.dev/images/gh-badge-level2.svg)](https://alessio-locatelli.github.io/client-query-cache/getting-started/installation/#verify-release-provenance)

**Speed up read-heavy, high-throughput Python applications.** `client-query-cache` serves eligible repeated PyMongo reads from memory, reducing read latency and avoiding MongoDB round trips on cache hits.

Keep your existing PyMongo client and queries. Use a [cached collection view](https://alessio-locatelli.github.io/client-query-cache/usage/cached-reads/) for repeated reads and the original collection for writes.

- **[Automatic invalidation](https://alessio-locatelli.github.io/client-query-cache/usage/consistency/)** uses MongoDB change streams to remove affected results after a write, even when another application makes the change.
- **[Synchronous](https://alessio-locatelli.github.io/client-query-cache/getting-started/synchronous/) and [asyncio](https://alessio-locatelli.github.io/client-query-cache/getting-started/asyncio/) APIs** work with PyMongo’s `MongoClient` and `AsyncMongoClient`, respectively.
- **[Rust-backed shared caching](https://alessio-locatelli.github.io/client-query-cache/operations/shared-cache/)** lets workers on one host reuse the same cached documents in native shared memory and share one change stream per active database.

![Illustrative read latency on a logarithmic scale: direct local MongoDB read, 133 microseconds; direct Atlas M0 read, 61.8 milliseconds; cached read in either deployment, 7.31 microseconds.](docs/user/assets/benchmark-latency-light.svg#gh-light-mode-only)
![Illustrative read latency on a logarithmic scale: direct local MongoDB read, 133 microseconds; direct Atlas M0 read, 61.8 milliseconds; cached read in either deployment, 7.31 microseconds.](docs/user/assets/benchmark-latency-dark.svg#gh-dark-mode-only)

The chart illustrates a process-local cache hit. Savings depend on your workload and the round trip to your database. [See the benchmark setup and measurements](https://alessio-locatelli.github.io/client-query-cache/benchmarks/#illustrative-read-latency).

## Quick start

This quick start uses the published package. Check its [Python, platform, and MongoDB requirements](https://alessio-locatelli.github.io/client-query-cache/getting-started/installation/#requirements) before installing. If you’re installing from a checkout of `main`, see the [development requirements](https://alessio-locatelli.github.io/client-query-cache/dev/getting-started/installation/#requirements).

```bash
uv add client-query-cache
```

Or use `pip install client-query-cache`.

Caching needs a supported MongoDB replica set or sharded cluster with database change-stream access. Reads on a standalone server bypass the cache and go through PyMongo. To try the example locally, [start a single-member replica set](https://alessio-locatelli.github.io/client-query-cache/getting-started/installation/#local-mongodb).

```python
from pymongo import MongoClient

from client_query_cache import CacheManager

with (
    MongoClient("mongodb://localhost:27017") as client,
    CacheManager(client) as cache_manager,
):
    collection = client["client_query_cache_tutorial"]["items"]
    cached_collection = cache_manager.get_cached_collection(collection)
    collection.replace_one(
        {"_id": "example"}, {"_id": "example", "value": 42}, upsert=True
    )
    cached_collection.find_one({"_id": "example"})
    cached_collection.find_one({"_id": "example"})  # Repeated reads can hit the cache.
```

The second lookup can reuse the first result. In a service, create the manager at startup, reuse it across requests, and close it before the client. The [synchronous](https://alessio-locatelli.github.io/client-query-cache/getting-started/synchronous/) and [asyncio](https://alessio-locatelli.github.io/client-query-cache/getting-started/asyncio/) quick starts show how to verify a cache hit.

After a write, including one made by another client, a cached read can return the old value until the cache processes the change notification. In [measurements](https://alessio-locatelli.github.io/client-query-cache/usage/consistency/#how-long-a-cached-read-can-stay-stale), that took milliseconds on a healthy change stream, but there is no fixed expiry or guaranteed maximum delay. If a request must see its own write, use [a direct PyMongo read with the appropriate session and concerns](https://alessio-locatelli.github.io/client-query-cache/usage/consistency/#read-after-write).

```mermaid
flowchart TB
    App["Python application"]
    API["client-query-cache"]
    Cache["In-memory cache<br/>(per-process or shared across processes)"]
    DB[("MongoDB")]

    App -->|"Query"| API
    API -->|"Cache lookup"| Cache
    Cache -->|"Hit"| API
    API -->|"Miss / bypass"| DB
    DB -.->|"Change-stream invalidation"| Cache
```

An eligible miss reads from the primary with majority read concern. Queries that require a different read preference or concern run through PyMongo. [Check which reads can be cached](https://alessio-locatelli.github.io/client-query-cache/reference/api/#bypass-conditions).

## Run an application

The [compact FastAPI example](https://alessio-locatelli.github.io/client-query-cache/examples/fastapi-minimal/) uses one `CacheManager` to reuse product reads across requests. When workers on one host often read the same products, the [shared FastAPI example](https://alessio-locatelli.github.io/client-query-cache/examples/fastapi-shared/) shows how `SharedCacheManager` lets one worker reuse another’s result. See the [manager comparison](https://alessio-locatelli.github.io/client-query-cache/getting-started/choose-a-manager/), [shared-cache benchmarks](https://alessio-locatelli.github.io/client-query-cache/benchmarks/shared-cache/), and [deployment requirements](https://alessio-locatelli.github.io/client-query-cache/operations/shared-cache/#supported-deployment).

[Deployment](https://alessio-locatelli.github.io/client-query-cache/operations/) · [API reference](https://alessio-locatelli.github.io/client-query-cache/reference/api/) · [Examples](https://alessio-locatelli.github.io/client-query-cache/examples/) · [FAQ](https://alessio-locatelli.github.io/client-query-cache/stable/faq/)

The library is tested against real MongoDB replica sets, including [concurrency stress tests](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/development/concurrency-stress-tests.md). Separate checks guard against [performance](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/development/performance-regression-guard.md) and [memory](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/development/memory-regression-tests.md) regressions.

---

> MongoDB is a registered trademark of MongoDB, Inc. This project is independent and is not affiliated with or endorsed by MongoDB, Inc.
