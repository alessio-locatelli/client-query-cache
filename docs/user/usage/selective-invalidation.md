# Selective invalidation

Normally, a write invalidates cached `find()` and `count_documents()` results for
its collection. Selective invalidation lets those results stay cached when the
write can be shown not to affect them.

Consider it for frequently read author feeds and counts in a collection receiving
writes for many authors: an insert for one author need not invalidate another
author's results.

## Options

See the [`SelectiveInvalidation` API reference](../reference/api.md#selective-invalidation) for option definitions, defaults, and supported filters. The examples use both options to keep author feeds and counts cached across unrelated writes.

## Configure a collection

The synchronous example assumes `client` is an existing PyMongo `MongoClient`
connected to a supported MongoDB deployment. For client and deployment setup, see
the [synchronous quick start](../getting-started/synchronous.md) or
[asyncio quick start](../getting-started/asyncio.md).

Configure the collection when creating its process-local manager:

```python
from client_query_cache import CacheManager, SelectiveInvalidation

with CacheManager(
    client,
    invalidation={
        ("blog", "posts"): SelectiveInvalidation(
            insert_partition_field="author_id",
            update_dependencies_for_counts=True,
        )
    },
) as manager:
    posts = manager["blog"]["posts"]
    query = {"author_id": 42, "published": True}
    feed = posts.find(query).sort("_id", -1).limit(20).to_list()
    count = posts.count_documents(query)
```

For asyncio, run this inside an async function with an existing PyMongo
`AsyncMongoClient` as `client`. Use the asynchronous manager and await cursor
consumption and counts:

```python
from client_query_cache.asynchronous import CacheManager, SelectiveInvalidation

async with CacheManager(
    client,
    invalidation={
        ("blog", "posts"): SelectiveInvalidation(
            insert_partition_field="author_id",
            update_dependencies_for_counts=True,
        )
    },
) as manager:
    posts = manager["blog"]["posts"]
    query = {"author_id": 42, "published": True}
    feed = await posts.find(query).sort("_id", -1).limit(20).to_list()
    count = await posts.count_documents(query)
```

## Configure a shared cache

For [workers sharing one cache](../operations/shared-cache.md), pass the same
mapping to the parent's `SharedCacheServer`, with `mongodb_uri` as the
deployment's connection string:

```python
from client_query_cache import SelectiveInvalidation, SharedCacheServer

with SharedCacheServer(
    mongodb_uri,
    ("blog",),
    invalidation={
        ("blog", "posts"): SelectiveInvalidation(
            insert_partition_field="author_id",
            update_dependencies_for_counts=True,
        )
    },
) as cache_server:
    connection = cache_server.connection
    # Pass connection to workers and wait for them to finish within this block.
```

Sync and asyncio workers inherit this policy from `connection` when they attach their [`SharedCacheManager`](../reference/shared-cache.md#worker-managers-and-reads).

## Which results stay cached

For the examples above, with both options enabled and simple collation, these
writes have the following effects after their change events have been processed:

| Write to `blog.posts`        | Cached author feed | Cached author count |
| ---------------------------- | ------------------ | ------------------- |
| Insert with `author_id=99`   | Preserved          | Preserved           |
| Insert with `author_id=42`   | Invalidated        | Invalidated         |
| Update only `views`          | Invalidated        | Preserved           |
| Update `published`           | Invalidated        | Invalidated         |
| Replace or delete a document | Invalidated        | Invalidated         |

## Costs and limitations

Selective invalidation is not automatically faster. It adds MongoDB and application
processing and extra event data to the existing change stream in exchange for
fewer database reads. In the [process-local measurements](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/development/selective-invalidation.md#costs-and-acceptance),
a policy enlarged each event by 35 bytes per insert and 47 bytes per update. When
the writes could not help the cached reads, it added 36–67 µs of application CPU
per update, about 0.4–0.7% of one CPU at 100 updates per second, and 5–26% more
MongoDB CPU. When they could, the policies reduced MongoDB CPU by 24–92% in the
measured workloads. Each process-local manager pays this cost on its own
stream; a shared owner pays it once per database for all its workers. It can help with expensive counts or large feeds that are
read frequently between unrelated writes. Mostly matching writes or infrequent
reads offer less opportunity to recover that extra cost.

Compare policies enabled and disabled with your queries, document sizes, and write
rates. Use the [eligibility exercise](eligibility.md) to check that your reads are
being cached, then [monitoring](../operations/monitoring.md) to compare hit rate,
request latency, application and MongoDB CPU, memory, and stream activity.

When evaluating your workload, check the [query eligibility, capacity, and fallback rules](../reference/api.md#selective-invalidation). For a read that must observe a preceding write, follow the [direct PyMongo read example](consistency.md#read-after-write).
