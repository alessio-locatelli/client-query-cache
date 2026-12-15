# Compact FastAPI application

This example uses process-local `CacheManager`. For a single cache shared by real HTTP workers, run the [FastAPI and Granian example](fastapi-shared.md). See [manager selection](../getting-started/choose-a-manager.md) before deployment.

This application owns one `AsyncMongoClient` and one `CacheManager` per lifespan. GET reads use a cached collection; PATCH writes and reads its response directly in a causally consistent session with majority concerns. `/metrics/cache` returns the public cache snapshot. The manager closes before its client.

Run the self-check from the repository checkout:

```console
uv run docs/examples/fastapi_minimal_example.py
```

Use a disposable deployment meeting the [MongoDB requirements](../getting-started/installation.md#requirements). The self-check resets and cleans `client_query_cache_example_fastapi_minimal`; the application lifespan itself never resets data. See [example prerequisites](index.md#prerequisites) for connection settings. The self-check uses FastAPI's in-process client and exposes no HTTP listener. The product and metrics endpoints have no authentication. Before serving them over HTTP, authenticate callers and check what they may read or update. For a multi-tenant service, see how the [catalogue example](fastapi.md#running-several-workers) gets the tenant from the authenticated user.

## Application

[Complete example source](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/examples/fastapi_minimal_example.py)

<!-- fmt:off -->

```python
--8<-- "docs/examples/fastapi_minimal_example.py:imports"
```

```python
--8<-- "docs/examples/fastapi_minimal_example.py:application"
```

<!-- fmt:on -->

The 1 KiB entry limit makes an oversized read easy to observe in the [exercise on oversized results](../usage/eligibility.md#oversized-result). Choose your application's budget using [capacity guidance](../operations/deployment.md#capacity-estimation).

## Read and write observations

The self-check verifies a miss followed by a hit, then updates the document through PATCH. The PATCH response contains the updated description without using the cache. It prints subsequent GET observations until an updated cache hit is observed, and checks the stream's invalidation count increased.

One possible ordering is:

```text
GET: original description, cache hit
PATCH: write acknowledged, direct response contains updated description
GET: original description, cache hit while the event is in flight
stream processes the event and invalidates the stored result
GET: updated description, cache miss
GET: updated description, cache hit
```

The first GET after PATCH can return either description. If the manager has already processed the change event, it fetches the updated value. Otherwise it can still serve the old one. The self-check waits up to five seconds to observe an updated hit. In production there is no guaranteed maximum delay, although [measured delays](../usage/consistency.md#how-long-a-cached-read-can-stay-stale) were milliseconds on a healthy change stream, and a direct read does not refresh the cache. See [read after write](../usage/consistency.md#read-after-write).

For deployment flags, pagination, and authorization, use the [catalogue reference](fastapi.md). For exporting counters to your telemetry system, use [monitoring](../operations/monitoring.md).
