# Documentation evidence campaign, December 2026

This campaign measured the performance and freshness figures that the public guides cite, after about 100 commits had changed `src/` since the previous measurements, and measured three cases that no harness covered: application-observed staleness, a silent change-stream stall, and stream work on a busy server. The guides cite these results under the evidence requirements of the [public documentation specification](../../../../../openspec/specs/public-library-documentation/spec.md). Raw outputs remain untracked.

## Environment

All runs used one host on 2026-12-14 with the library code of `v1.1.0`; the campaign branch adds only research drivers and documentation. Reports name revision `063c788`, which contains the same `src/`.

| Item             | Value                                                                                                                  |
| ---------------- | ---------------------------------------------------------------------------------------------------------------------- |
| CPU              | AMD Ryzen 3 210, eight logical CPUs                                                                                    |
| Operating system | Fedora 45 Toolbx container, Linux 7.3.8, glibc 2.44, Podman 6.2.1                                                      |
| Python           | CPython 3.15.2                                                                                                         |
| PyMongo          | 4.20.3                                                                                                                 |
| Wheel            | `client_query_cache-1.1.0-cp314-abi3-manylinux_2_28_x86_64.whl` built with `just build`, extension SHA-256 `6ce0826c…` |
| Local MongoDB    | pinned `mongo:9.0.9` single-member replica set, limited to one CPU and 1 GiB unless a section states otherwise         |
| Hosted MongoDB   | MongoDB Atlas M0 (free) replica set, AWS `eu-north-1`, MongoDB 8.0.40, about 60 ms round trip from the host            |

These were the latest stable MongoDB, PyMongo and Python releases; Atlas manages its own server version. The host was not dedicated, but builds and tests were stopped during the runs.

## Staleness after an acknowledged write

`development/research/staleness_window/run.py` measures how long after a writer's acknowledged majority write a cached read can still return the previous value, on one host clock. One reader thread polls `find_one({"_id": "probe"})` through a cached view; a separate writer process increments the document's `revision` field at a fixed interval. A command listener classifies each read as a hit or a miss.

- A read is stale for a write when it **started** after the write's acknowledgement and returned an older revision. A read already in flight may legitimately return the old value.
- The window is the completion of the last stale read minus the acknowledgement. It is a lower bound within the observation resolution: the poll interval plus the read's duration.
- A write counts only when the reader's latest read before it was a hit of the previous revision, so a cold cache cannot shorten the windows. Excluded writes are reported.

The local runs used 1,000 writes 50 ms apart; the Atlas runs used 600 writes 500 ms apart, after a 100-write trial that reported no throttling.

| Target   | Manager       | Poll | Measured writes (excluded) | Writes with a stale read | Window P50 / P95 / P99 / max, ms | Resolution, ms |
| -------- | ------------- | ---- | -------------------------: | -----------------------: | -------------------------------: | -------------: |
| Local    | Process-local | 1 ms |                  1,000 (0) |                89 (8.9%) |        0.10 / 0.26 / 0.37 / 0.37 |           1.08 |
| Local    | Process-local | none |                    996 (4) |               996 (100%) |        15.7 / 30.9 / 36.3 / 43.4 |          0.008 |
| Local    | Shared        | 1 ms |                  860 (140) |              162 (18.8%) |        0.14 / 0.32 / 0.45 / 0.49 |           1.08 |
| Local    | Shared        | none |                   940 (60) |              939 (99.9%) |        0.20 / 0.30 / 0.34 / 0.44 |          0.007 |
| Atlas M0 | Process-local | 1 ms |                    600 (0) |                10 (1.7%) |        0.19 / 11.4 / 11.4 / 11.4 |           1.14 |
| Atlas M0 | Shared        | 1 ms |                    599 (1) |              305 (50.9%) |        48.1 / 56.9 / 63.3 / 86.6 |           1.10 |

The resolution is the poll interval plus the 99th percentile hit duration; scheduling delays and misses can space reads further apart, so it is approximate. No write was incomplete, and one write in the unpaced process-local run was superseded. With a 1 ms poll, the local windows lie below the resolution: most writes show no stale read because the first read that started after the acknowledgement already returned the new value.

The unpaced process-local reader held the GIL almost continuously, and the manager's stream thread processed each event a median of 16 ms after the acknowledgement; 96% of the windows exceeded 10 ms. The shared owner, in its own process, kept its windows under 0.5 ms in the same configuration. The local shared runs excluded more writes because a shared miss returns before the owner has stored the result.

Over the network, the 100-write trials gave the same picture: no process-local write and 50 of 99 shared writes had a stale read, with a shared maximum of 64.0 ms. The shared result is consistent with the owner's fixed 100 ms stream wait, which leaves the stream without a pending request for one round trip after every empty response; the process-local default wait is 1,000 ms. This explanation was not measured separately.

Misses from Atlas took 61.0–62.9 ms at the median in these runs; cached hits took 11–12 µs with the 1 ms poll and about 5 µs without it. The driver only measures synchronous managers.

## Silent change-stream stall

`development/research/stream_stall/run.py` pauses a `FaultableProxy` between a cache client and the local replica set. The proxy keeps connections open and forwards nothing, so the stream receives no error. A direct writer commits one update every 100 ms throughout. The reader runs in a child process and records the start, completion and outcome of every cached read every 10 ms, plus PyMongo command events and the manager's stream health.

- Process-local variants send the manager's whole client through the proxy, so misses stall too.
- The shared variant sends only the owner's client through the proxy; the worker's client stays direct.
- A repetition ends 10 s after the first completed fallback read, or at a 120 s deadline. No repetition reached the deadline, so no observation is censored.

Five repetitions per variant; ranges span the repetitions:

| Variant                                | Stale hits continued after the stall, s | First fallback read                                 |
| -------------------------------------- | --------------------------------------: | --------------------------------------------------- |
| `CacheManager`, PyMongo defaults       |                        58.6 (58.5–58.6) | blocked 30.0 s, then `ServerSelectionTimeoutError`  |
| `CacheManager`, `socketTimeoutMS=5000` |                        20.2 (20.1–20.4) | blocked 38.4 s, then cancelled by PyMongo           |
| `CacheManager`, `timeoutMS=2000`       |                           2.0 (2.0–2.0) | `NetworkTimeout` after 2.0 s, five times            |
| `SharedCacheManager`, defaults         |                           2.9 (2.9–3.0) | about 790 direct misses succeeded, each within 4 ms |

Measured from the acknowledgement of the first write that the stale value did not reflect, staleness was 0.09 s shorter than these times.

With PyMongo defaults, the client's awaited heartbeat failed 28 s after the stall and cleared the connection pool, which failed the in-flight `getMore`. Hits continued while the stream retried and stopped when the retry's server selection failed 30 s later. With `socketTimeoutMS=5000`, the `getMore` failed after 5 s and the resume `aggregate` 5 s later, yet hits continued for another 10 s. With `timeoutMS=2000`, the first failed `getMore` stopped hits. Shared workers stopped hits through the owner's three-second progress-expiry safeguard.

Process-local stale hits exceeded 30 s with defaults, so [issue #626](https://github.com/alessio-locatelli/client-query-cache/issues/626) proposes a bound like the shared owner's. The proxy stalled every connection of the client, including PyMongo's monitoring, and the observed recovery depended on its heartbeat failure and pool clearing. A stall that affects only the change stream may leave fallback reads and monitoring working; its stale-hit duration was not measured.

## MongoDB server contention

`development/research/server_contention/run.py` asks whether stream work slows other operations on a busy server. The replica set was limited to one CPU and held 1,000 documents. Closed-loop reader processes ran `find_one({"value": n})` on the unindexed `value` field, a collection scan that makes the server CPU the bottleneck. Calibration without writes reached 49% of the CPU with one reader and 99.7% with two, so every block used two readers. A paced writer thread issued one update per 60 calibrated reads, 114 per second.

Four `CacheManager` instances, each with its own client and telemetry, first read the collection until they served a hit, which activated their database streams and registered the namespace; they served no reads afterwards. Each block warmed for 3 s and measured 30 s; reads, writes, MongoDB CPU and `getMore` counters all cover the same measured interval. Five pairs alternated the order of zero and four streams. After every block, each stream reported healthy and had invalidated exactly as many writes as the writer committed.

| Streams |     Reads/s | P50 / P95 / P99 latency, ms |    Writes/s | `getMore`/s |
| ------: | ----------: | --------------------------: | ----------: | ----------: |
|       0 | 3,567–4,872 |           0.38 / 0.66 / 2.8 | 113.7–113.9 |           0 |
|       4 | 2,729–3,420 |           0.39 / 0.76 / 9.3 | 113.8–114.0 |     449–450 |

Latency columns show medians of the five blocks. Every block held the write rate within 5%. Paired, the four streams reduced read throughput by 17% (4–38%) and raised P95 latency by 19% (1–46%) and P99 latency by 156% (14–484%). The server ran at 100% of its CPU in both arms. Each stream issued about one `getMore` per write. The first pair differed most, and the spread across pairs shows that five pairs bound the effect only roughly.

An earlier run that aimed at 316 writes per second could not hold that rate in either arm and completed about 30% fewer writes with streams, so it was repeated at a sustainable rate.

Idle controls ran 60 s without reads or writes. Four streams added 0.030 CPU seconds per stream per minute (0.028–0.032), or about 0.05% of one CPU, and 60 `getMore` commands per stream per minute, one per one-second await.

These cells describe one CPU-limited server at saturation with an expensive read. A server with spare CPU absorbs the same work as utilization.

### Aggregate CPU and infrastructure cost

The harnesses that compare whole workloads give the aggregate MongoDB CPU difference between direct and cached paths: 11–22 ms per balanced stream-cost run, and −35% with one worker and +21% with four in the [concurrent-worker run](#concurrent-workers-with-writes). Each difference combines reads avoided, misses, writes and streams, so dividing it by writes or streams would not give a per-unit cost.

Whether added CPU or operations change a bill depends on the plan. MongoDB Atlas, as one example, charges [clusters by tier and hour](https://www.mongodb.com/docs/atlas/billing/cluster-configuration-costs/), prices [Flex clusters by operations per second](https://www.mongodb.com/docs/atlas/billing/atlas-flex-costs/) counted from the operation counters, which include `getMore`, with 100 operations per second in the base price, and [throttles free clusters](https://www.mongodb.com/docs/atlas/reference/free-shared-limitations/) above 100 operations per second. Added CPU therefore costs money on tier-priced plans only when it requires a larger tier, while each idle process-local stream adds about one operation per second on operation-priced plans. This campaign estimates no prices.

## Shared-cache identity reads

`just benchmark-shared-cache` measured the installed wheel with four workers, 4,096 hot identities and 4 KiB documents against a replica set limited to two CPUs and 1 GiB, as [its guide](../../../../user/benchmarks/shared-cache.md#identity-read-workload) describes. Values are medians of three windows of 8,000 reads. The `--validate --disable-telemetry` run gives latency; the `--validate --diagnostics` run confirmed 8,000 hits per hot window, zero hits per cold window and zero bypasses everywhere, and gives CPU and memory, including completed shared admissions.

| Workload | Model | Path        | Median / P95 / P99 µs | Measured CPU s | Total PSS MiB |
| -------- | ----- | ----------- | --------------------: | -------------: | ------------: |
| Hot      | Sync  | Direct      | 258.5 / 319.4 / 361.7 |           1.29 |         169.1 |
| Hot      | Sync  | Independent |     6.5 / 10.4 / 15.3 |           0.07 |         242.6 |
| Hot      | Sync  | Shared      |      6.1 / 8.2 / 11.1 |           0.06 |         241.5 |
| Hot      | Async | Direct      | 357.2 / 445.0 / 614.5 |           2.24 |         170.6 |
| Hot      | Async | Independent |     7.2 / 10.3 / 16.4 |           0.07 |         244.2 |
| Hot      | Async | Shared      |     6.5 / 10.6 / 12.1 |           0.06 |         243.1 |
| Cold     | Sync  | Direct      | 261.8 / 322.9 / 357.2 |           1.30 |         169.2 |
| Cold     | Sync  | Independent | 309.0 / 381.3 / 437.4 |           1.66 |         278.6 |
| Cold     | Sync  | Shared      | 324.2 / 400.5 / 466.3 |           1.95 |         288.4 |
| Cold     | Async | Direct      | 355.4 / 441.2 / 614.2 |           2.28 |         170.6 |
| Cold     | Async | Independent | 413.6 / 509.6 / 671.9 |           2.73 |         280.2 |
| Cold     | Async | Shared      | 430.5 / 552.4 / 821.9 |           3.11 |         290.2 |

A miss cost 47 µs (18%) sync and 58 µs (16%) async more than a direct read with process-local managers, and 62 µs (24%) and 75 µs (21%) with the shared manager. Hot MongoDB CPU fell from 0.48–0.51 s per window to zero; cold windows used 0.51–0.57 s against 0.49–0.52 s for direct reads. The shared owner occupied about 52 MiB in hot windows and 97 MiB in cold ones.

### Larger results

A second cold run used `--method find --result-documents 40 --document-bytes 256 --samples 1024`: each read returned 40 documents of 256 bytes. The run with the default 4 KiB documents did not start within the harness's 300 s readiness limit, because its distinct cold results would have exceeded the replica set's 1 GiB memory.

| Model | Direct µs |     Independent µs |            Shared µs |
| ----- | --------: | -----------------: | -------------------: |
| Sync  |     396.4 | 600.1 (+204, +51%) |  791.1 (+395, +100%) |
| Async |     531.3 | 711.7 (+180, +34%) | 1,001.3 (+470, +88%) |

The extra cost of a miss grows with the result: the shared owner encodes and stores every document. The retired invalidation-scope harness measured about 120–140 µs for a comparable process-local miss on 2026-10-17.

### uvloop

`just benchmark-shared-cache --async-loop uvloop` repeated the async cold cells. Process-local misses took 391.5 µs against 413.6 µs with asyncio (−22 µs, −5%), direct reads 339.6 µs against 355.4 µs, and shared misses 418.2 µs against 430.5 µs. One run per loop; the asyncio run preceded the uvloop run by four minutes.

## Stream-cost matrix

`just benchmark-stream-cost -- --direct-path-proxy` ran all twelve workloads in 7 s. Each workload seeds 100 documents and runs its sampled reads and writes once with direct reads and once with a cached view, reads before writes. Only the balanced workloads measure MongoDB CPU and bytes separately for the two runs; the others report the CPU of both runs together.

| Workload       | Documents | Reads / writes | MongoDB CPU s, direct → cached | Received bytes | Cached hits | Read P50 µs, direct / hit / miss |
| -------------- | --------- | -------------: | -----------------------------: | -------------: | ----------: | -------------------------------: |
| Idle           | 200 B     |          0 / 0 |                 0.002 together |              — |           — |                                — |
| Idle           | 2 KB      |          0 / 0 |                 0.002 together |              — |           — |                                — |
| Idle           | 20 KB     |          0 / 0 |                 0.001 together |              — |           — |                                — |
| Read-heavy     | 200 B     |       100 / 10 |                 0.016 together |              — |   40 of 100 |                   170 / 22 / 198 |
| Read-heavy     | 2 KB      |       100 / 10 |                 0.018 together |              — |   34 of 100 |                   192 / 24 / 227 |
| Read-heavy     | 20 KB     |       100 / 10 |                 0.038 together |              — |   38 of 100 |                   221 / 24 / 261 |
| Balanced       | 200 B     |        50 / 50 |           0.033 → 0.044 (+34%) |         +57.2% |    13 of 50 |                   177 / 23 / 213 |
| Balanced       | 2 KB      |        50 / 50 |           0.029 → 0.051 (+74%) |         −55.0% |    14 of 50 |                   171 / 19 / 217 |
| Balanced       | 20 KB     |        50 / 50 |           0.037 → 0.049 (+35%) |         −94.5% |    10 of 50 |                   212 / 24 / 259 |
| Write-dominant | 200 B     |       10 / 100 |                 0.119 together |              — |     1 of 10 |                   262 / 30 / 304 |
| Write-dominant | 2 KB      |       10 / 100 |                 0.104 together |              — |     1 of 10 |                   220 / 32 / 271 |
| Write-dominant | 20 KB     |       10 / 100 |                 0.114 together |              — |     2 of 10 |                   241 / 21 / 307 |

Sent bytes fell by 11.4% in every balanced workload. One run of these sizes cannot establish stable percentages. The [concurrent-worker measurement](#concurrent-workers-with-writes) is the evidence for MongoDB CPU in a sustained workload.

## Concurrent workers with writes

The [concurrent-worker steady phase](../../../research/concurrent-worker-workload.md#reproduce) ran with its frozen version 1 configuration: one or four asyncio workers at 1,831 reads per second in total, one update per 20 reads, 4 KiB documents, and a replica set limited to two CPUs and 2 GiB. All 48 windows were usable. Means of 12 blocks, with 95% block-bootstrap intervals for the ratios:

| Workers | Measure                |    Direct | Independent | Ratio (95% interval) |
| ------: | ---------------------- | --------: | ----------: | -------------------- |
|       1 | Request P50            |   0.97 ms |     0.54 ms | ×0.553 (0.553–0.554) |
|       1 | Request P95            |   1.70 ms |     1.10 ms | ×0.647 (0.646–0.648) |
|       1 | Request P99            |   2.11 ms |     1.70 ms | ×0.803 (0.800–0.806) |
|       1 | MongoDB CPU per window |    13.0 s |       8.4 s | ×0.646 (0.642–0.651) |
|       1 | Worker CPU per read    |    326 µs |       98 µs | ×0.301 (0.299–0.303) |
|       1 | Steady group PSS       |  48.3 MiB |    53.3 MiB | ×1.104 (1.101–1.107) |
|       1 | Peak group PSS         |  51.0 MiB |    56.1 MiB | ×1.100 (1.096–1.105) |
|       1 | Harness CPU per window |    3.75 s |      4.28 s | ×1.142 (1.133–1.151) |
|       4 | Request P50            |   1.12 ms |     0.76 ms | ×0.674 (0.671–0.676) |
|       4 | Request P95            |   1.63 ms |     1.70 ms | ×1.042 (1.037–1.046) |
|       4 | Request P99            |   1.76 ms |     2.03 ms | ×1.155 (1.152–1.159) |
|       4 | MongoDB CPU per window |    13.4 s |      16.2 s | ×1.212 (1.201–1.224) |
|       4 | Worker CPU per read    |    465 µs |      354 µs | ×0.762 (0.754–0.769) |
|       4 | Steady group PSS       | 171.8 MiB |   191.7 MiB | ×1.116 (1.114–1.118) |
|       4 | Peak group PSS         | 174.4 MiB |   195.0 MiB | ×1.118 (1.116–1.121) |
|       4 | Harness CPU per window |    4.79 s |      5.63 s | ×1.175 (1.163–1.187) |

Hits were 104,394 of 109,860 reads with one worker (95%) and about 88,307 of 109,860 with four (80%), as in October. Invalidation lag, server commit to applied invalidation, averaged 3.7 ms (P50) and 7.2 ms (P95) with one worker and 4.0 ms and 5.7 ms with four, with a clock-offset uncertainty of about 3.1 ms. Block P50s ranged from 2.9 to 4.7 ms; block P95s ranged from 4.3 to 18.0 ms with one worker and from 4.7 to 8.8 ms with four. The [research note](../../../research/concurrent-worker-workload.md#accounting) defines each measure. Workers' MongoDB traffic fell from 546 MB per window to 33 MB with one worker and 131 MB with four.

Compared with the October run on another host, one cached worker now lowers MongoDB CPU instead of raising it by 9%, and four raise it by 21% instead of 10%. The host, the MongoDB version (9.0.9 instead of 8.3.11) and the code all changed, so this run does not attribute the differences. The steady phase took 58 minutes.

## Process memory

`development/research/process_memory/measure.py run --scenarios small-entries large-keys --runs 5` measured fresh processes in seeded random order, as the [process memory report](../../process-memory/summary.md#reproduce) describes, with the pinned MongoDB image for the server and the measured processes. Each cell filled 64,001 results of 59 bytes, 3.6 MiB of BSON, with limits disabled. Values are medians of five runs of cached minus direct PSS. Warm growth subtracts the difference already present at the baseline checkpoint, as the earlier report did.

| Filters                       | API   |      Warm ΔPSS, MiB | Baseline ΔPSS, MiB | Warm growth, MiB | Growth ÷ BSON | After close, ΔPSS MiB |
| ----------------------------- | ----- | ------------------: | -----------------: | ---------------: | ------------: | --------------------: |
| One field (`small-entries`)   | sync  |    40.8 (40.3–41.1) |                2.9 |             37.9 |          10.5 |         8.9 (7.6–9.7) |
| One field (`small-entries`)   | async |    40.8 (40.5–41.2) |                3.0 |             37.8 |          10.5 |      15.6 (14.6–16.2) |
| 48-value `$in` (`large-keys`) | sync  | 265.3 (264.9–265.5) |                3.0 |            262.3 |          72.9 |      13.2 (11.6–13.5) |
| 48-value `$in` (`large-keys`) | async | 264.7 (264.2–265.3) |                3.0 |            261.7 |          72.7 |      24.1 (20.8–32.1) |

The native-core campaign measured 37.7 MiB and 261.8 MiB of warm growth for the same shapes, and the later native-internals campaign 38.18 MiB and 262.39 MiB; the current revision matches both within 1 MiB. The run took 22 minutes.

## Read-latency chart

`just latency-chart "Atlas M0"` measured 133 µs for a direct local read (`read_heavy-small`), 61.8 ms for a direct Atlas M0 read and 7.31 µs for a cached hit, and regenerated the chart in the README and the benchmark guide. Three runs that day measured 115–153 µs for the local direct read, whose workload samples only 100 reads; the chart shows the last.

## Reproduce

Build the wheel and configure the container bridge:

```bash
just build
source development/scripts/testcontainers-bridge.sh
```

Staleness, with `REAL_MONGODB_URI` in `.env` for the hosted target:

```bash
uv run --env-file .env -- python -m development.research.staleness_window.run --manager local --target local --writes 1000 --write-interval 0.05 --poll-interval 0.001 --output /tmp/agents/staleness/local-local.json
uv run --env-file .env -- python -m development.research.staleness_window.run --manager shared --target remote --writes 600 --write-interval 0.5 --poll-interval 0.001 --output /tmp/agents/staleness/remote-shared.json
```

Vary `--manager` and `--target`, and use `--poll-interval 0` for the unpaced reader. Each local run takes about a minute and each 600-write remote run about five. The hosted user needs no permission to drop databases: the driver drops only its own collection.

Stall, contention and the retained harnesses:

```bash
uv run -- python -m development.research.stream_stall.run --output-dir /tmp/agents/stall
uv run -- python -m development.research.server_contention.run --output /tmp/agents/server-contention.json
just benchmark-shared-cache -- --output /tmp/agents/shared-cache.json --validate --disable-telemetry
just benchmark-shared-cache -- --output /tmp/agents/shared-cache-resources.json --validate --diagnostics
just benchmark-shared-cache -- --output /tmp/agents/shared-cache-find40.json --validate --disable-telemetry --method find --result-documents 40 --document-bytes 256 --samples 1024 --workloads cold
just benchmark-shared-cache --async-loop uvloop -- --output /tmp/agents/shared-cache-uvloop.json --validate --disable-telemetry --models async --workloads cold
just benchmark-stream-cost -- --output-dir /tmp/agents/stream-cost --direct-path-proxy
just latency-chart "Atlas M0"
uv run -- python -m development.benchmarks.stream_cost.shared_cache.run --phase steady --config docs/development/reports/concurrent-worker-workload/v1/config.json --output .cache/benchmark-reports/concurrent-worker-workload/steady.json
uv run -- python -m development.benchmarks.stream_cost.shared_cache.analysis .cache/benchmark-reports/concurrent-worker-workload/steady.json --config docs/development/reports/concurrent-worker-workload/v1/config.json --phase steady --blocks 12
uv run -- python -m development.research.process_memory.measure run --runs 5 --scenarios small-entries large-keys --output /tmp/agents/process-memory.json
uv run -- python -m development.research.process_memory.measure summarize /tmp/agents/process-memory.json
```

The stall run takes about 17 minutes, the contention run about 17 minutes, each shared-cache run about two minutes, the concurrent-worker steady phase about an hour, the process-memory run about 22 minutes, and the stream-cost matrix seconds; a single stream-cost workload took 3 s.

## Limits

One host and one hosted deployment; the hosted deployment is a shared free tier whose latency varies. The staleness reader polls one document from one thread, so it does not show how an application's own request handling delays its stream. The stall experiment induces one failure, a proxy that stops forwarding; other failures, such as a server that keeps responding to heartbeats while its stream stalls, can behave differently. The contention test uses one expensive query shape at saturation.
