# Proposal

## Why

A `CacheManager` keeps serving cached hits while its change stream silently stops delivering responses, until PyMongo reports a failure: 59 s with PyMongo's default settings in the campaign's stall measurements, which the [stream-stall report](../../../../docs/development/reports/stream-stall/summary.md#client-wide-stall) cites. When only the stream's connection stalls and PyMongo's monitoring keeps working, nothing bounds it. The `SharedCacheServer` owner stops worker hits after its three-second progress expiry, but its stream stays blocked on the stalled connection and serves its pre-stall entries again as soon as the next response arrives. [Issue #626](https://github.com/alessio-locatelli/client-query-cache/issues/626) tracks this gap for both cache architectures.

## What Changes

- Every database stream supervisor bounds each change-stream poll with its own deadline, derived from the manager's `max_await_time_ms`. A poll without a response before the deadline makes the database unavailable, clears its cached data, and reopens the stream from the current position. This applies to synchronous and asyncio `CacheManager` and to the `SharedCacheServer` owner. The owner keeps its three-second progress expiry and clears a database's cached data when a poll succeeds after that expiry, before hits resume.
- Stream polls no longer use the client's `timeoutMS` or `socketTimeoutMS`. Application operations on the same client keep their own timeouts.
- `FaultableProxy` can stall only the connections that carry change-stream commands, and the `development/research/stream_stall` experiment gains variants for that fault and observes recovery after it ends.
- Public guides, the changelog and the stall report describe the bound, the cache clearing it causes, and the guarantees it does not provide.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `change-stream-coherency`: adds the poll-deadline, stalled-poll and stall-guidance requirements, and updates the execution-model equivalence and await-time guidance requirements.
- `shared-worker-cache`: adds a requirement that the owner's streams apply the poll deadline alongside progress expiry, and that progress reviving after an expiry clears the database first.

## Impact

- Library code: `src/client_query_cache/synchronous/_streams.py`, `src/client_query_cache/asynchronous/_streams.py`, `src/client_query_cache/_core/stream_options.py`, `src/client_query_cache/_core/stream_health.py`, `src/client_query_cache/_core/stream_events.py`, `src/client_query_cache/_shared/coordinator.py`. No public API or native code changes.
- Tests: stream fakes in `tests/stream_fakes.py` and the stream unit, integration, shared-cache and stress tests that replace stream iteration; `tests/benchmark/test_stream_stall.py`; `tests/benchmark/stream_cost/test_faultable_proxy.py`.
- Research: `development/benchmarks/stream_cost/shared_cache/owner.py` (`FaultableProxy`) and `development/research/stream_stall/run.py`; a new stall report under `docs/development/reports/` replacing the campaign summary's stall section.
- Documentation: `docs/user/usage/consistency.md`, `docs/user/faq.md`, `docs/user/reference/api.md`, `docs/user/operations/deployment.md`, `docs/user/operations/shared-cache.md`, `docs/user/operations/monitoring.md`, `CHANGELOG.md`.
