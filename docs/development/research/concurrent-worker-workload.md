# Concurrent worker workload

This study measured how direct MongoDB reads compare with independent per-worker cache managers when several application worker processes serve reads while writes change the documents they read. It gives the [shared-invalidation investigation #87](https://github.com/alessio-locatelli/client-query-cache/issues/87) a steady-state baseline and complements the [shared worker cache study](shared-worker-cache-feasibility.md). The comparison is descriptive: nothing ships from it, so it has no promotion gate.

**Results:** the [December 2026 steady phase](../reports/documentation-evidence/2026-12/summary.md#concurrent-workers-with-writes) holds the current measurements. The [October 2026 results](https://github.com/alessio-locatelli/client-query-cache/blob/ff9348340c4af1c6a0590e4ad9ca4c0124a8f7be/docs/development/research/concurrent-worker-workload.md#results) remain available at their revision, including the attribution of worker CPU growth and per-block lag ranges.

## What was measured

The [version 1 registration](../reports/concurrent-worker-workload/v1/registration.md) and its frozen [configuration](../reports/concurrent-worker-workload/v1/config.json) define the workload, measures and analysis. In short:

- **Direct** workers read MongoDB with primary read preference and majority read concern.
- **Independent** workers each own a supported `CacheManager` with a 96 MiB budget and their own change stream.

One or four asyncio worker processes, each with four requests in flight, issue `find_one({"_id": key})` on an open-loop schedule of 1,831 reads/s in total. Every worker walks its own seeded permutation of a 1,024-document hot set (about 4.3 MiB of encoded 4 KiB documents), so no key belongs to one worker, as with a load balancer. A harness writer pool issues 5,493 `$inc` updates per 60-second window, one per 20 offered reads, cycling through the hot set. Each worker reads the whole hot set before the window. Latency runs from each request's scheduled issue time, so queueing counts. The steady phase ran 12 blocks, alternating the path order by block parity, and every window recreated the data, processes and caches.

## Accounting

CPU per window covers the 60-second application window and the drain. MongoDB CPU is the replica-set container's cgroup; worker CPU includes each worker's embedded MongoDB byte proxy; harness CPU includes the 200 ms PSS sampler, the clock observer, the writer pool and its byte proxies. Group PSS counts worker processes, and PSS splits shared pages so that each counts once. Lag is the worker host's wall clock when the manager applied an invalidation minus the change event's `wallTime`, adjusted by the server-minus-host offset estimated from `hello` samples.

## Calibration

Read-only closed-loop probes found one direct worker to be the weakest cell at about 4,900 reads/s, which proposed 3,663 reads/s. With writes running, one of its one-worker direct validation windows ended with 9 requests outstanding against a bound of 8, so the registered rule halved the rate once to 1,831 reads/s, which every validation window sustained. The [calibration result](../reports/concurrent-worker-workload/v1/registration.md#calibration-result) records the probe ranges and dispatch lateness.

## Excluded comparison

A shared Redis cache was not compared. It would match this library's freshness only with an invalidator for every MongoDB write, either application write-path deletes, which miss other writers, or a change-stream consumer that this project would have to build and operate. Either way the comparison would measure that invalidator and Redis's network round trip, not a deployment choice available to users of this library, and a TTL-only Redis setup offers different freshness. Shared invalidation stays under [#87](https://github.com/alessio-locatelli/client-query-cache/issues/87).

## Limitations

One host and a local replica set understate network latency, which a cache hit avoids, and overstate the CPU that direct reads compete for. The workload has one database, uniform key popularity, 4 KiB documents, asyncio workers and one write per 20 reads; other write rates, document sizes, worker counts or a remote MongoDB can change every result. The frozen rate was calibrated on another host in October 2026; the current steady phase records whether every window met the overload rule.

## Reproduce

For fresh measurements, use the [contributor environment](../../../CONTRIBUTING.md) and configure the container bridge:

```bash
source development/scripts/testcontainers-bridge.sh
uv run -- python -m development.benchmarks.stream_cost.shared_cache.run --phase steady --config docs/development/reports/concurrent-worker-workload/v1/config.json --output .cache/benchmark-reports/concurrent-worker-workload/steady.json
uv run -- python -m development.benchmarks.stream_cost.shared_cache.analysis .cache/benchmark-reports/concurrent-worker-workload/steady.json --config docs/development/reports/concurrent-worker-workload/v1/config.json --phase steady --blocks 12
```

The steady phase takes about an hour. A run interrupted by the host can continue with `--resume <earlier report>`. The [historical registration](../reports/concurrent-worker-workload/v1/registration.md#reproduction) records the original smoke and calibration commands. The configuration SHA-256 is `2057af0088101622b441f977fbc9bd78397f2e023fafd8b092cc1e74d1b6d0bc`. Raw reports remain untracked.
