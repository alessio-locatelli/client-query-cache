# Asyncio quick start

[Install the library](installation.md#install) and [start the local MongoDB replica set](installation.md#local-mongodb) before running this example. It writes one document to a dedicated tutorial collection and reads it through the asyncio process-local `CacheManager`.

The example enables telemetry to show whether a read used the cache. Caching also works with the default settings, which leave statistics disabled.

```python
import asyncio

from pymongo import AsyncMongoClient

from client_query_cache.asynchronous import CacheConfig, CacheManager


async def main() -> None:
    async with (
        AsyncMongoClient("mongodb://localhost:27017") as client,
        CacheManager(
            client, cache_config=CacheConfig(enable_telemetry=True)
        ) as cache_manager,
    ):
        collection = client["client_query_cache_tutorial"]["items"]
        cached_collection = cache_manager.get_cached_collection(collection)

        await collection.replace_one(
            {"_id": "example"}, {"_id": "example", "value": 42}, upsert=True
        )

        first = await cached_collection.find_one({"_id": "example"})
        repeated = await cached_collection.find_one({"_id": "example"})
        print(first, repeated)
        print("Cache hits:", cache_manager.snapshot().hits)

        items = await cached_collection.find({"value": 42}).to_list()
        print(items)


asyncio.run(main())
```

Save the program as `quick_start_async.py` and run `python quick_start_async.py`. Both lookups should print `{'_id': 'example', 'value': 42}`. A positive hit count means the manager served a stored result without running that query in MongoDB.

If the count is zero, check `cache_manager.stream_health_snapshot(collection.database.name).status` and `cache_manager.snapshot().bypass_reasons` inside the `async with` block. Both diagnostics are synchronous. Repeat the awaited lookup on the same manager once the stream is healthy. If it stays unavailable, check the [MongoDB topology and permissions](installation.md#requirements). The [cache diagnostics exercise](../usage/eligibility.md) demonstrates a miss followed by a hit on a healthy stream.

Use the PyMongo collection for writes. `find()` returns an async cursor immediately: use `async for document in cached_collection.find(...)` to iterate it. Await `aggregate()` to receive its async command cursor, then iterate it or await `cursor.to_list()`. Use `.raw` when a read must execute against MongoDB. See [cached reads](../usage/cached-reads.md).

The `async with` block closes the manager before the client. Outside a context manager, call `await cache_manager.close()` before `await client.close()`. The manager owns its background streams and cached data, and you own the client. Keep both alive across application requests; see [deployment](../operations/deployment.md).

Even an awaited read can return the old value until the manager processes the write’s change notification. In [measurements](../usage/consistency.md#how-long-a-cached-read-can-stay-stale), that took milliseconds on a healthy change stream, but there is no guaranteed maximum. Use a direct PyMongo read with suitable session and concerns for freshness requirements; see [consistency](../usage/consistency.md). Eligible cache misses read from the primary with `majority` read concern even though this program leaves read concern unspecified, so they can differ from a direct read that uses the deployment's default, normally `local`; see [bypass conditions](../reference/api.md#bypass-conditions).

## Optional uvloop

Consider [uvloop](https://github.com/MagicStack/uvloop) for process-local workloads dominated by cache misses on `_id` lookups. With 4 KiB documents and four worker processes, each awaiting one read at a time, a miss took 391 µs at the median with uvloop against 414 µs with asyncio, about 5% less. This single run does not establish a speedup for cache hits, shared caching or concurrent requests on one loop; the [campaign report](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/development/reports/documentation-evidence/2026-12/summary.md#uvloop) records it. Measure your application's workload before choosing a loop.

If your application installs uvloop, replace the example's final line with:

```python
import uvloop

asyncio.run(main(), loop_factory=uvloop.new_event_loop)
```

The library does not require, install or configure uvloop. Standard asyncio remains supported.
