# FastAPI with shared caching and Granian

Run multiple HTTP workers that reuse product documents and one MongoDB change stream. One parent starts `SharedCacheServer`; Granian passes its connection to spawned application loaders. Each worker's FastAPI lifespan creates an `AsyncMongoClient` and attaches an asyncio `SharedCacheManager`. The owner stays outside the workers.

A product lookup uses both its `_id` and `tenant_id`, so workers can reuse the same filtered result. See [manager selection](../getting-started/choose-a-manager.md) for the full comparison.

## Run and verify

From the repository checkout, with the [example prerequisites](index.md#prerequisites):

```console
uv run docs/examples/fastapi_shared_example.py
```

The self-check starts Granian with two spawned workers on a free localhost port and uses real HTTP connections. It resets and cleans `client_query_cache_example_fastapi_shared`; use a disposable deployment meeting the [MongoDB requirements](../getting-started/installation.md#requirements). It fails unless:

1. Two different worker PIDs answer HTTP requests.
2. Worker A warms a product and records a cache hit.
3. Worker B's first product read records a shared hit and **zero MongoDB `find` commands**.
4. A raw PATCH returns the updated document, invalidation forces a refetch, and both workers subsequently hit the updated value.
5. `/diagnostics` shows each worker the same owner incarnation, healthy streams and a populated cache.
6. Both workers close their managers before their clients, and the parent closes the cache server after worker shutdown.

The product response includes worker-local cumulative counters, and `/diagnostics` combines the worker's bypass reasons from `snapshot()` with `await manager.owner_snapshot()`; see [shared-manager diagnostics](../operations/monitoring.md#shared-manager-diagnostics) for how to read them. The optional `worker_pid` query parameter rejects a request handled by another worker before accessing storage, so verification can target each process without warming the second worker accidentally. This is demonstration instrumentation, not a routing mechanism for an application. Snapshot differences only identify individual requests in this isolated, sequential self-check.

The program prints evidence resembling:

```text
shared hit: worker 123 warmed; worker 124 read with zero MongoDB finds
invalidation: both workers hit the updated document after a raw PATCH
diagnostics: both workers report one owner with a healthy stream and bypass reasons [{...}, {...}]
worker 123: shared manager closed before client
worker 124: shared manager closed before client
parent: shared cache server closed after workers
```

It can take several reads for the stream to start and the owner to store a result. GET may return the old description after PATCH until the cache processes the change. The self-check’s deadlines apply only to the demonstration. See [consistency](../usage/consistency.md).

## Serve the application

The server listens on localhost and does not authenticate requests. Its product read and update both use the fixed tenant `demo`. Before exposing it, authenticate each caller, check which tenant and actions they are allowed to access, and use that tenant in both cached and direct queries. A tenant ID supplied in a request is insufficient. Restrict access to diagnostics and follow the [shared connection security requirements](../operations/shared-cache.md#security-and-monitoring).

```console
uv run docs/examples/fastapi_shared_example.py --serve --workers 4 --port 8000
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/products/book
curl http://127.0.0.1:8000/diagnostics
```

Serve mode leaves existing data intact. Insert a product into `client_query_cache_example_fastapi_shared.products` using your normal MongoDB tools, for example `{_id: "book", description: "A product description", tenant_id: "demo"}`; a missing product returns 404. Update it with:

```console
curl -X PATCH http://127.0.0.1:8000/products/book \
  -H 'Content-Type: application/json' \
  -d '{"description":"An updated description"}'
```

PATCH uses PyMongo's `find_one_and_update(..., return_document=AFTER)` with majority write concern. Its response comes from the write, while subsequent GETs can lag until invalidation arrives. In [measurements](../usage/consistency.md#how-long-a-cached-read-can-stay-stale), that took milliseconds on a healthy change stream. Stop with Ctrl+C for graceful cleanup.

## Application lifecycle

The example pins Granian and uses its [programmatic `serve(target_loader=..., wrap_loader=False)` API](https://github.com/emmett-framework/granian/blob/v2.8.4/granian/server/common.py). A picklable `functools.partial` carries only the connection; it creates the FastAPI app inside each worker. The script selects the `spawn` process method and runs the ASGI lifespan in each worker. The ordinary `granian module:app --workers N` command alone cannot distribute this parent's live connection; run the provided launcher.

<!-- fmt:off -->

```python
--8<-- "docs/examples/fastapi_shared_example.py:application"
```

<!-- fmt:on -->

The [complete source](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/examples/fastapi_shared_example.py) includes imports, response types, command counting and the HTTP self-check. The parent and each worker use bounded MongoDB operation timeouts; configure those for your own service and shutdown policy. See [shared deployment](../operations/shared-cache.md) for capacity, outage behavior and security.
