# Selective invalidation

Normally, a write invalidates cached `find()` and `count_documents()` results for
its collection. Selective invalidation lets those results stay cached when the
write can be shown not to affect them.

Consider it for frequently read author feeds and counts in a collection receiving
writes for many authors: an insert for one author need not invalidate another
author's results.

## Options

`SelectiveInvalidation` has two independent options, both off by default:

- `insert_partition_field` names a top-level document field that separates unrelated inserts, such as `"author_id"`. A cached `find()` or `count_documents()` result whose filter requires one value of that field, such as `{"author_id": 42}`, survives inserts of documents with a different value.
- `update_dependencies_for_counts=True` lets a cached `count_documents()` result survive updates that change only fields its filter does not reference. The library reads those fields from the filter: a count of `{"author_id": 42, "published": True}` survives an update of `views`, but not of `published`.

A policy with neither option enabled has no effect. The [API reference](../reference/api.md#selective-invalidation) lists the supported filters and values.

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

Sync and asyncio workers inherit the policies from `connection` and read through their [`SharedCacheManager`](../reference/shared-cache.md#worker-managers-and-reads) without further configuration. Each policy must name one of the server's databases.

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

Updates still invalidate feeds, because `update_dependencies_for_counts` applies only to counts. Index hints disable count retention through updates, while a separately supported insert partition can still protect that count.

## Costs and limitations

Selective invalidation is not automatically faster. It adds MongoDB and application
processing and extra event data to the existing change stream in exchange for
fewer database reads. Each process-local manager pays this cost on its own
stream; a shared owner pays it once per database for all its workers. It can help with expensive counts or large feeds that are
read frequently between unrelated writes. Mostly matching writes or infrequent
reads offer less opportunity to recover that extra cost.

Compare policies enabled and disabled with your queries, document sizes, and write
rates. Use the [eligibility exercise](eligibility.md) to check that your reads are
being cached, then [monitoring](../operations/monitoring.md) to compare hit rate,
request latency, application and MongoDB CPU, memory, and stream activity.

When a write cannot be shown to be irrelevant, cached results are invalidated as
usual. Unsupported cases can still be cached if otherwise eligible. If the manager has no room to track another partition value or set of count fields, queries that need one use normal collection-wide invalidation.
See the [API reference](../reference/api.md#selective-invalidation)
for supported query shapes, bounds, and fallback rules. Other read methods retain
their existing behavior; writes and administration use `.raw` or the original
PyMongo handles. `SharedCacheManager` does not accept these policies; configure
them on `SharedCacheServer`.

The existing [eventual-consistency contract](consistency.md) applies. Selective
retention adds no read-after-write barrier: a cached read can still precede
processing of a relevant event. Use direct PyMongo reads when fresh server
execution is required.
