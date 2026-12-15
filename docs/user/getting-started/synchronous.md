# Synchronous quick start

[Install the library](installation.md#install) and [start the local MongoDB replica set](installation.md#local-mongodb) before running this example. It writes one document to a dedicated tutorial collection and reads it through a process-local `CacheManager`.

The example enables telemetry to show whether a read used the cache. Caching also works with the default settings, which leave statistics disabled.

```python
from pymongo import MongoClient

from client_query_cache import CacheConfig, CacheManager

with (
    MongoClient("mongodb://localhost:27017") as client,
    CacheManager(
        client, cache_config=CacheConfig(enable_telemetry=True)
    ) as cache_manager,
):
    collection = client["client_query_cache_tutorial"]["items"]
    cached_collection = cache_manager.get_cached_collection(collection)

    collection.replace_one(
        {"_id": "example"}, {"_id": "example", "value": 42}, upsert=True
    )

    first = cached_collection.find_one({"_id": "example"})
    repeated = cached_collection.find_one({"_id": "example"})
    print(first, repeated)
    print("Cache hits:", cache_manager.snapshot().hits)

    items = list(cached_collection.find({"value": 42}))
    print(items)
```

Save the program as `quick_start.py` and run `python quick_start.py`. Both lookups should print `{'_id': 'example', 'value': 42}`. A positive hit count means the manager served a stored result without running that query in MongoDB.

If the count is zero, check `cache_manager.stream_health_snapshot(collection.database.name).status` and `cache_manager.snapshot().bypass_reasons` inside the `with` block. Repeat the lookup on the same manager once the stream is healthy. If it stays unavailable, check the [MongoDB topology and permissions](installation.md#requirements). The [cache diagnostics exercise](../usage/eligibility.md) demonstrates a miss followed by a hit on a healthy stream.

Keep the PyMongo `collection` for writes and administration. The cached view exposes [six read methods](../usage/cached-reads.md); `find` and `aggregate` return cursors. Iterate them or use `list(cursor)` / `cursor.to_list()` to materialize their documents. Use `.raw` when a read must execute against MongoDB.

The context managers close the cache manager before the client. A manager never closes your client, and closing only the client leaves the manager's background task running. Reuse a long-lived manager across application requests; see [deployment](../operations/deployment.md#capacity-estimation).

A cached read can still return the old value until the manager processes the write’s change notification. In [measurements](../usage/consistency.md#how-long-a-cached-read-can-stay-stale), that took milliseconds on a healthy change stream, but there is no guaranteed maximum. Use a direct PyMongo read where freshness is required, with the appropriate session and concerns; see [consistency](../usage/consistency.md). Eligible cache misses read from the primary with `majority` read concern even though this program leaves read concern unspecified, so they can differ from a direct read that uses the deployment's default, normally `local`; see [bypass conditions](../reference/api.md#bypass-conditions).
