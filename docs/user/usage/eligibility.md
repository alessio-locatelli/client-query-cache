# Observe cache eligibility

To check whether a query can use the cache, start with the [query and option rules](../reference/api.md#bypass-conditions) and the [additional restrictions for shared reads](../reference/shared-cache.md#worker-managers-and-reads).

To see what happened to a particular read, run the [compact FastAPI self-check](../examples/fastapi-minimal.md) on a disposable replica set. It compares process-local snapshots before and after each read. A rise in `hits` means a stored result was reused. A rise in `misses` means a lookup found no usable result. `bypass_reasons` explains why the manager skipped a cache operation, and `oversized_bypasses` counts results too large to store. For cross-worker reuse, run the [shared FastAPI self-check](../examples/fastapi-shared.md).

In the excerpts, `owned` holds the application resources and `observed_bypass` takes the before-and-after snapshots around a fully consumed read.

## Miss followed by hit

With the stream healthy and the document not yet cached, the first request records one miss and the repeated request records one hit. The self-check seeds the document before starting the application and waits for a healthy stream so startup or a concurrent write does not obscure the result.

<!-- fmt:off -->

```python
--8<-- "docs/examples/fastapi_minimal_example.py:reuse"
```

<!-- fmt:on -->

## Deliberate bypasses

Each operation below delivers a document but records one ordinary bypass and one matching reason, with no hit or miss. Returning a result alone is not evidence it was cached.

| Operation                                | `bypass_reasons` observation           |
| ---------------------------------------- | -------------------------------------- |
| Session-bound `find_one`                 | `session` increases by one             |
| `find` with `allow_partial_results=True` | `unsupported_options` increases by one |
| Aggregation with `$sample`               | `unsafe_pipeline` increases by one     |

<!-- fmt:off -->

```python
--8<-- "docs/examples/fastapi_minimal_example.py:session"
```

```python
--8<-- "docs/examples/fastapi_minimal_example.py:cursor"
```

```python
--8<-- "docs/examples/fastapi_minimal_example.py:sample"
```

<!-- fmt:on -->

The sampling pipeline is executed inside the self-check's observation wrapper so the snapshot difference covers both `aggregate()` and cursor consumption. It selects the seeded book before sampling, making delivery predictable while the pipeline remains ineligible for caching.

The library cannot tell which bypasses your application intends: the same `session` bypass can be a deliberate freshness choice or an accidental loss of caching. To catch unintended bypasses, enable telemetry in your integration tests and compare snapshots taken around the code under test. Reads bypass while a database's stream starts, so take the first snapshot only after a read on each database and `stream_health_snapshot()` reports `healthy`, as the self-check does. Run no other reads through the same manager between the two snapshots.

```python
from client_query_cache import BypassReason


def unexpected_bypasses(before, after, expected):
    previous = {item.reason: item.count for item in before.bypass_reasons}
    return {
        item.reason: item.count - previous[item.reason]
        for item in after.bypass_reasons
        if item.reason not in expected and item.count > previous[item.reason]
    }


before = cache_manager.snapshot()
run_code_under_test()
assert not unexpected_bypasses(
    before, cache_manager.snapshot(), expected={BypassReason.SESSION}
)
```

For a shared manager, use `SharedBypassReason` and check stream status in [`owner_snapshot()`](../operations/monitoring.md#owner-snapshot).

## Oversized result

The example sets `max_entry_bytes` to 1 KiB and seeds a document with a 2,048-character description. Reading it delivers the complete document, records one miss and one `oversized_bypasses` event, and leaves ordinary `bypasses` unchanged. The document is still too large to store on the next read.

<!-- fmt:off -->

```python
--8<-- "docs/examples/fastapi_minimal_example.py:oversized"
```

<!-- fmt:on -->

## Direct reads

The PATCH response uses the raw collection and leaves hit, miss, and bypass counters unchanged. A direct read is not a cache bypass: it never enters the cached view. Session-bound reads through the cached view do enter it and record `session` bypasses.

In a running service, concurrent requests contribute to the same manager-wide counters. See [how to interpret cache statistics](../operations/monitoring.md#observability). To check a single read there, with or without telemetry, observe its MongoDB commands instead. PyMongo delivers [command events](https://pymongo.readthedocs.io/en/stable/api/pymongo/monitoring.html) synchronously in the thread or task that runs the read, so a listener can attribute each command to that read through a [`ContextVar`](https://docs.python.org/3/library/contextvars.html) the application sets around it. Keep it set until the read's cursor is fully consumed, because cursors send their commands lazily. A read that completes successfully without an application-read command was a hit; a miss or bypass sends one, so commands cannot tell a miss from a bypass. Count only application-read commands, as described in [MongoDB read savings](../operations/monitoring.md#mongodb-read-savings).
