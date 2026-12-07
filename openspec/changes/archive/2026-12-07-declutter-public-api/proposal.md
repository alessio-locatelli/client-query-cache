# Proposal

## Why

The `1.0.0` release ([#582](https://github.com/alessio-locatelli/client-query-cache/pull/582)) freezes every public name for `1.x`, yet the public surface includes implementation components, benchmark and research instrumentation, and test conveniences that became public by mistake, such as the native cache core, raw invalidation timestamps, a lag-window plan, and explanatory strings returned as data. Each one would need a deprecation cycle or a major release to remove after `1.0.0`. This change declutters the surface first, so it is a prerequisite of the release.

## What Changes

- Audit every public name, member, field, and parameter against one rule: a public item stays only when there is a meaningful explanation of why and how a backend developer building on MongoDB and PyMongo uses it in a real project (`design.md` D1).
- **BREAKING**: make private or retire every item without such an explanation. This covers the cache core and the manager's `cache_core` attribute, the stream-supervision classes, `UnsupportedCacheRequestError`, the retention-decline record kinds, alias counts, configuration echoes and lifecycle in cache snapshots, benchmark fields of stream-cost snapshots, stream-cost reset, the lag-window configuration, and undocumented shared-manager members. The full list is in the `design.md` D1 audit table.
- **BREAKING**: rename `CacheCoreConfig` to `CacheConfig`, make `register_cache_metrics` take a `manager` parameter that accepts only managers, count aliases in `entry_count`, and report retention declines as two counters (`design.md` D3).
- Move runtime features that exist only for benchmarks or tests out of the installed package; benchmarks and tests adapt, importing private production interfaces where feasible (`design.md` D2).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `cache-core`: no advanced inspection interface; snapshot entry counts, retention declines, and stream-cost snapshots expose only application-facing observations.
- `cached-read-api`: the documented set of public manager members.
- `otel-metrics`: registration takes a manager only; lag percentiles come from rolling samples; gauges state their own clock caveat and entry-count meaning.
- `telemetry-control`: the configuration class name and the list of gated diagnostics.
- `stream-cost-observability`: a rolling lag buffer, stream recovery that keeps cumulative counters, and snapshots without explanatory text.
- `shared-worker-cache`: documented shared-manager members only.
- `stream-cost-benchmarking`: the benchmark harness owns lag capture windows, plans, and resampling.
- `type-annotations`: core recording parameters are internal.

## Impact

- `src/client_query_cache/` (package exports, managers, configuration, snapshots, stream-cost statistics, OpenTelemetry bridge, shared managers and diagnostics), the Rust extension and `_shared_index.pyi`
- `tests/`, `development/benchmarks/`, `development/research/`, `development/scripts/pgo_training.py`
- `README.md`, `docs/user/`, `docs/examples/`, `docs/development/`, `context7.json`, `CHANGELOG.md`
- #582: on rebase, its `release-1-0-0` change drops the stream-class removal (moved here) and its `CacheCore` documentation.
