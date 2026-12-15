# Stream cost benchmark reports

Use these measurements to understand the cost of process-local caching and MongoDB change streams. For cross-process sharing, use the [shared-cache measurements](shared-cache.md). Start with [workload evaluation](index.md) before running a benchmark.

## Reports

The [December 2026 stream-cost matrix](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/development/reports/documentation-evidence/2026-12/summary.md#stream-cost-matrix) ran every workload on the current code. Each workload samples 50–110 operations, so its percentages are not stable estimates. For sustained costs, use [what caching costs](index.md#what-caching-costs) and the [concurrent-write study](index.md#multiple-workers-with-concurrent-writes).

A hit avoids a database round trip. Misses add admission work; writes add invalidation work. Compare CPU, memory, network traffic and tail latency alongside hits, using matching workloads and environments. A smaller latency number alone does not establish lower total cost.

### Change-stream resource cost

In the balanced workloads, with reads and writes in equal numbers, cached runs used 11–22 ms more MongoDB CPU over the whole run than direct reads (+34% to +74%). They received 55% and 95% fewer bytes with 2 KB and 20 KB documents, where avoided document fetches outweighed polling traffic, and 57% more with 200-byte documents.

### Change-stream await time

Process-local managers default to a **1,000 ms** maximum idle stream wait. The [recorded comparison](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/development/reports/stream-cost/await-v1/summary.md) did not qualify any larger setting: incomplete paired comparisons left the active invalidation-lag requirement unresolved. That is inconclusive evidence, not proof that every larger wait is slower.

The wait bounds an idle server poll, not invalidation latency or network-failure detection. See the [API option and timeout interaction](../reference/api.md#change-stream-await-time) before overriding it. The public shared server uses a separate [fixed wait](../reference/shared-cache.md#server-and-connection) and exposes no override.

### Wire compression

The [compression comparison](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/development/reports/stream-cost/compression-v1/summary.md) measured Snappy, zlib and Zstandard against no compression. All saved bytes on that host; none met every registered CPU and invalidation-lag criterion. The study supports no universal compressor recommendation.

Compression belongs to your PyMongo client and affects all its operations. Use [PyMongo's compression guidance](https://www.mongodb.com/docs/languages/python/pymongo-driver/current/connect/connection-options/network-compression/) and measure your document sizes and network conditions before changing it.

## Reproduce

From a repository checkout, follow the [container runtime setup](shared-cache.md#reproduce), then run against the runner's disposable replica set:

```console
just benchmark-stream-cost -- --output-dir /tmp/agents/stream-cost
```

Optional `--direct-path-proxy` measures bytes on the dedicated client/container path. Repeat `--workload <name>`, for example `--workload read_heavy-small`, to run only those workloads. Keep raw outputs untracked. The [maintainer protocols](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/development/stream-cost-benchmarks.md) contain the decision-evidence, await-time and compression commands, statistical gates and environment limits. The await-time matrix takes roughly three hours on the recorded host; inspect existing evidence before rerunning it.

The manual **Stream cost benchmark** GitHub Actions workflow also produces a `stream-cost-reports` artifact for its selected revision. Compare matching rows across comparable runs; timing variation is evidence to investigate, while setup and report-validation errors fail the workflow.
