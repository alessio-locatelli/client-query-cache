# Benchmarks

For an adoption checklist, start with [Should you use this?](../getting-started/should-you-use-this.md). Compare [manager capabilities](../getting-started/choose-a-manager.md) before applying a measurement to your deployment.

The [shared-cache comparison](shared-cache.md) measures the Rust-backed public API against direct reads and independent process-local caches. Sharing reduces duplicate values and streams, but the owner process can offset the memory saved, and misses take [longer than with process-local caches](#what-caching-costs). The measurements below describe process-local caching unless stated otherwise.

## Is caching a good fit for your workload?

Before enabling the cache for a workload, weigh these factors — each is covered by the [retained reports](stream-cost.md#reports) or by
[deployment guidance](../operations/deployment.md):

- **Read/write ratio.** Caching benefits read-heavy and balanced workloads the most; a write-dominant workload pays
  the cost of processing a change-stream event and invalidating cache entries on every write, while a shrinking
  share of reads ever reach a warm entry before it's invalidated again. Compare the `read_heavy`, `balanced`, and
  `write_dominant` [reports](stream-cost.md#reports) for a sense of the difference.
- **Query shape.** `find_one` filters that pin an exact `_id` under simple collation, including additional predicates, and qualifying unique-index `find_one` reads survive writes to other documents. Other cached reads in a frequently written collection mostly miss, and each miss adds [tens to hundreds of microseconds](#what-caching-costs) of client work to a direct read, depending on the result size and manager. See the [invalidation scope research](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/development/research/invalidation-scope.md) for the measured workload and limits.
- **Topology and process model.** Caching a database costs one change-stream cursor per active database per
  `CacheManager` instance (see [capacity estimation](../operations/deployment.md#capacity-estimation)); a high-fan-out or
  short-lived-process deployment, or a manager watching many databases, pays that [fixed cost](#what-caching-costs) more often or more
  times over, which can outweigh the benefit for that deployment shape even when the read/write ratio looks
  favorable.
- **Document size.** Larger results cost [more to admit](#what-caching-costs) and encode into the cache and are more likely to exceed
  `max_entry_bytes` and bypass entirely. Compare the small/medium/large report variants for a workload with a
  document size similar to yours. If your application repeatedly reads large, nested results, profile cyclic garbage
  collection while it decodes those results. If collection accounts for a meaningful share of read latency, test
  threshold changes against your application's memory use and tail latency. See the [garbage collection benchmark](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/development/research/garbage-collection.md).
- **Stream health.** Caching only helps while a database's change stream is healthy; a database with frequent
  network interruptions, or a MongoDB server or topology that can't provide change streams at all (see
  [system requirements](../getting-started/installation.md#requirements)), bypasses the cache for that traffic instead of
  raising an error.

Measure the chosen manager against direct reads under your own query mix and write traffic. Record latency percentiles, hit rate, database and application CPU, and combined worker/owner memory at equal throughput.

## What caching costs

These measurements ran on 2026-12-14 on one host against a local replica set unless stated otherwise. The [campaign report](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/development/reports/documentation-evidence/2026-12/summary.md) records the revision, environment and limits of each one.

**Hits and misses.** A miss also stores its result, so it adds a fixed amount of client work to the database round trip; the percentage that adds depends on how long the round trip takes. Against a local replica set, with four worker processes, a `find_one()` by `_id` of a 4 KiB document took 259 µs (sync) and 357 µs (async) directly and 6–7 µs as a hit. A miss added 47–58 µs with process-local managers and 62–75 µs with the shared manager, 16–24% of those local reads. For a 40-document `find()` of 256-byte documents, a miss added 180–204 µs and 395–470 µs, so the added work grows with the result. In that local `_id` workload, one process-local hit saved about as much time as five misses added. Against a deployment 60 ms away, a 50 µs addition is under 0.1% of a read, and each hit saves about 63 ms. See the [shared-cache measurements](shared-cache.md#release-measurements).

**Change streams.** Each process-local manager keeps one change stream for each database it caches; a shared owner keeps one for all its workers. Without writes, a process-local stream sends one `getMore` command per second, its default one-second wait, and cost MongoDB 0.030 CPU seconds per minute, about 0.05% of one CPU. The shared owner's fixed 100 ms wait allows up to ten `getMore` commands per second for each database; this rate follows from the implementation and was not measured. Every write to a cached database reaches each of its streams. Whether the reads that hits avoid outweigh that work depends on the write rate and the number of streams: in the [concurrent-write study](#multiple-workers-with-concurrent-writes), caching lowered MongoDB CPU by 35% with one worker and raised it by 21% with four.

**On a busy server.** When MongoDB has no spare CPU, stream work takes it from other operations. On a replica set limited to one CPU and saturated by collection-scan reads, with writes held at 114 per second, four process-local streams reduced read throughput by 17% (4–38% across five pairs) and raised the 95th percentile latency by 19% (1–46%). The [contention measurement](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/development/reports/documentation-evidence/2026-12/summary.md#mongodb-server-contention) describes the setup and its variation. A server with spare CPU absorbs the same work as additional utilization.

**Does it cost money?** Caching changes a bill only through the resources that your plan charges for:

- Plans priced by server size, such as [MongoDB Atlas clusters](https://www.mongodb.com/docs/atlas/billing/cluster-configuration-costs/) billed hourly by tier, cost more only if the added stream work requires a larger server. Hits remove reads, which can offset it.
- Plans priced by operations count stream polls. [Atlas Flex](https://www.mongodb.com/docs/atlas/billing/atlas-flex-costs/) sets its price by operations per second, includes 100 in its base price, and counts them from the server's operation counters, which include `getMore` commands. An idle process-local stream adds about one operation per second; each hit avoids one read.
- Rate-limited tiers count them too: [Atlas free clusters](https://www.mongodb.com/docs/atlas/reference/free-shared-limitations/) throttle above 100 operations per second.

For memory, see [memory beyond the cache budget](../operations/deployment.md#memory-beyond-the-cache-budget).

## Illustrative read latency

![Illustrative read latency on a logarithmic scale: direct local MongoDB read, 133 microseconds; direct Atlas M0 read, 61.8 milliseconds; cached read in either deployment, 7.31 microseconds.](../assets/benchmark-latency-light.svg#gh-light-mode-only)
![Illustrative read latency on a logarithmic scale: direct local MongoDB read, 133 microseconds; direct Atlas M0 read, 61.8 milliseconds; cached read in either deployment, 7.31 microseconds.](../assets/benchmark-latency-dark.svg#gh-dark-mode-only)

Direct reads in two deployments show the range: the local-server row is the median from a `read_heavy`, small-document run of the [stream cost benchmark](stream-cost.md#reproduce); the remote row is the median of one batch from the [real-server benchmark](https://github.com/alessio-locatelli/client-query-cache/blob/main/CONTRIBUTING.md#real-server-benchmark) against the hosted deployment named in the chart — plotted on a logarithmic axis given the size of the gap. A cache hit never touches the network, so one cached-read row covers both deployments. It shows the median of repeated hits on a CPU already running at full speed; after the CPU idles, for example while other requests wait on the network, power saving made the same hit take 20–60 µs instead of 6–8 µs in the [chart decision record](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/development/decisions/latency-chart-composition.md). No number is a universal performance guarantee for your own workload or deployment — see [Stream cost benchmarks](stream-cost.md) for the full local workload matrix and how to reproduce it.

See [stream cost measurements](stream-cost.md) for the retained workload matrix, await-time and compression evidence, reproduction commands, and measurement limitations.

## Multiple workers with concurrent writes

One benchmark compared direct PyMongo reads with a cache manager in each worker process while writes kept changing the cached documents. One or four asyncio worker processes served 1,831 `find_one()` reads per second by `_id` across 1,024 documents of 4 KiB, and one update every 20 reads changed one of those documents. Everything ran on one 8-thread host, with MongoDB in a local single-member replica set limited to two CPUs. Values are means of 12 blocks of 60 seconds, measured on 2026-12-14.

| Measure                     | 1 worker, direct → cached | 4 workers, direct → cached |
| --------------------------- | ------------------------- | -------------------------- |
| Median request latency      | 0.97 → 0.54 ms            | 1.12 → 0.76 ms             |
| 99th percentile latency     | 2.1 → 1.7 ms              | 1.8 → 2.0 ms               |
| Worker CPU per read         | 326 → 98 µs               | 465 → 354 µs               |
| MongoDB CPU per window      | 13.0 → 8.4 s (−35%)       | 13.4 → 16.2 s (+21%)       |
| Memory of all workers       | 48 → 53 MiB               | 172 → 192 MiB              |
| Reads answered by the cache | 95%                       | 80%                        |

Each update removes the cached document from every worker, so more workers mean more misses. With one worker, the reads the cache answered saved more MongoDB CPU than its stream and misses used. With four, MongoDB fed four streams and served each worker's misses after every update, and its CPU rose by 2.8 s per window, about 5% of one CPU. A [shared cache](shared-cache.md) keeps one stream and one copy for all workers. Invalidation reached a cached worker within about 4 ms of the commit at the median and 6–7 ms at the 95th percentile, with about 3 ms of clock uncertainty.

These figures describe this workload and host, not a guarantee for yours. A remote MongoDB adds network latency that a cache hit avoids (see [illustrative read latency](#illustrative-read-latency)), and other write rates, document sizes or worker counts change the balance. Maintainers can read the [campaign report](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/development/reports/documentation-evidence/2026-12/summary.md#concurrent-workers-with-writes) for intervals, limits and reproduction commands.

## Performance regression guard

The repository compares representative cache operations between the base and proposed revisions of a pull request on the same runner. This check helps detect cache performance regressions; it does not establish a performance guarantee for your application or replace the broader stream cost measurements. Maintainers can read the [guard policy source](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/development/performance-regression-guard.md) for workloads, thresholds, reports, and review exceptions.
