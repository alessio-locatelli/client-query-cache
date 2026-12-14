# Documentation evidence campaign, December 2026

This campaign measured the performance and freshness figures that the public guides cite, after about 100 commits had changed `src/` since the previous measurements, and measured three cases that no harness covered: application-observed staleness, a silent change-stream stall, and stream work on a busy server. The guides cite these results under the evidence requirements of the [public documentation specification](../../../../../openspec/specs/public-library-documentation/spec.md). Raw outputs remain untracked.

## Environment

All local runs used one host on 2026-12-14 and the library code of `main` at `b3884434`; the campaign branch added only research drivers and documentation. Reports name revision `f2ab7c7` or `a7636c1`, which contain the same `src/`.

| Item             | Value                                                                                                                  |
| ---------------- | ---------------------------------------------------------------------------------------------------------------------- |
| CPU              | AMD Ryzen 3 210, eight logical CPUs                                                                                    |
| Operating system | Fedora 45 Toolbx container, Linux 7.3.8, glibc 2.44, Podman 6.2.1                                                      |
| Python           | CPython 3.15.2                                                                                                         |
| PyMongo          | 4.19.0 in the development environment; 4.20.3 in the isolated wheel environment of `just benchmark-shared-cache`       |
| Wheel            | `client_query_cache-1.1.0-cp314-abi3-manylinux_2_28_x86_64.whl` built with `just build`, extension SHA-256 `3a19689c…` |
| Local MongoDB    | pinned `mongo:9.0.8` single-member replica set, limited to one CPU and 1 GiB unless a section states otherwise         |
| Hosted MongoDB   | MongoDB Atlas M0 (free) replica set, AWS `eu-north-1`, MongoDB 8.0.40, about 60 ms round trip from the host            |

The host was not dedicated, but builds and tests were stopped during the runs.

## Staleness after an acknowledged write

`development/research/staleness_window/run.py` measures how long after a writer's acknowledged majority write a cached read can still return the previous value, on one host clock. One reader thread polls `find_one({"_id": "probe"})` through a cached view; a separate writer process increments the document's `revision` field at a fixed interval. A command listener classifies each read as a hit or a miss.

- A read is stale for a write when it **started** after the write's acknowledgement and returned an older revision. A read already in flight may legitimately return the old value.
- The window is the completion of the last stale read minus the acknowledgement. It is a lower bound within the observation resolution: the poll interval plus the read's duration.
- A write counts only when the reader's latest read before it was a hit of the previous revision, so a cold cache cannot shorten the windows. Excluded writes are reported.

The local runs used 1,000 writes 50 ms apart; the Atlas runs used 600 writes 500 ms apart, after a 100-write trial that reported no throttling.

| Target   | Manager       | Poll | Measured writes (excluded) | Writes with a stale read | Window P50 / P95 / P99 / max, ms | Resolution, ms |
| -------- | ------------- | ---- | -------------------------: | -----------------------: | -------------------------------: | -------------: |
| Local    | Process-local | 1 ms |                  1,000 (0) |              102 (10.2%) |        0.12 / 0.32 / 0.39 / 0.39 |           1.10 |
| Local    | Process-local | none |                    995 (5) |               995 (100%) |        20.2 / 31.2 / 36.2 / 45.5 |          0.008 |
| Local    | Shared        | 1 ms |                  841 (159) |              188 (22.4%) |        0.16 / 0.36 / 0.47 / 0.49 |           1.08 |
| Local    | Shared        | none |                   959 (41) |              958 (99.9%) |        0.21 / 0.30 / 0.36 / 2.18 |          0.008 |
| Atlas M0 | Process-local | 1 ms |                    600 (0) |                 3 (0.5%) |         7.4 / 10.2 / 10.2 / 10.2 |           1.14 |
| Atlas M0 | Shared        | 1 ms |                    599 (1) |              300 (50.1%) |        47.9 / 57.3 / 68.6 / 97.6 |           1.09 |

No write was incomplete or superseded except four superseded writes in the unpaced process-local run. With a 1 ms poll, the windows lie below the resolution locally: most writes show no stale read because the first read that started after the acknowledgement already returned the new value.

The unpaced process-local reader held the GIL almost continuously, and the manager's stream thread processed each event about 20 ms after the acknowledgement; 95% of the windows exceeded 10 ms. The shared owner, in its own process, kept its windows under 2.2 ms in the same configuration. The local shared runs excluded more writes because a shared miss returns before the owner has stored the result.

Over the network, the 100-write trials gave the same picture: 3 of 100 process-local writes and 52 of 99 shared writes had a stale read, with maxima of 8.1 ms and 58.3 ms. The shared result is consistent with the owner's fixed 100 ms stream wait, which leaves the stream without a pending request for one round trip after every empty response; the process-local default wait is 1,000 ms. This explanation was not measured separately.

Misses from Atlas took 61.5–63.0 ms at the median in these runs; cached hits took 11–12 µs with the 1 ms poll and about 5 µs without it.

## Silent change-stream stall

`development/research/stream_stall/run.py` pauses a `FaultableProxy` between a cache client and the local replica set. The proxy keeps connections open and forwards nothing, so the stream receives no error. A direct writer commits one update every 100 ms throughout. The reader runs in a child process and records the start, completion and outcome of every cached read every 10 ms, plus PyMongo command events and the manager's stream health.

- Process-local variants send the manager's whole client through the proxy, so misses stall too.
- The shared variant sends only the owner's client through the proxy; the worker's client stays direct.
- A repetition ends 10 s after the first completed fallback read, or at a 120 s deadline. No repetition reached the deadline, so no observation is censored.

Five repetitions per variant; ranges span the repetitions:

| Variant                                | Stale hits continued after the stall, s | First fallback read                                 |
| -------------------------------------- | --------------------------------------: | --------------------------------------------------- |
| `CacheManager`, PyMongo defaults       |                        58.6 (58.6–58.7) | blocked 30.0 s, then `ServerSelectionTimeoutError`  |
| `CacheManager`, `socketTimeoutMS=5000` |                        20.3 (20.3–20.3) | blocked 38.3 s, then cancelled by PyMongo           |
| `CacheManager`, `timeoutMS=2000`       |                           2.0 (2.0–2.0) | `NetworkTimeout` after 2.0 s, five times            |
| `SharedCacheManager`, defaults         |                           2.9 (2.9–3.0) | about 790 direct misses succeeded, each within 4 ms |

Measured from the acknowledgement of the first write that the stale value did not reflect, staleness was 0.09 s shorter than these times.

With PyMongo defaults, the client's awaited heartbeat failed 28 s after the stall and cleared the connection pool, which failed the in-flight `getMore`. Hits continued while the stream retried and stopped when the retry's server selection failed 30 s later. With `socketTimeoutMS=5000`, the `getMore` failed after 5 s and the resume `aggregate` 5 s later, yet hits continued for another 10 s. With `timeoutMS=2000`, the first failed `getMore` stopped hits. Shared workers stopped hits through the owner's three-second progress-expiry safeguard.

Process-local stale hits exceeded 30 s with defaults, so [issue #626](https://github.com/alessio-locatelli/client-query-cache/issues/626) proposes a bound like the shared owner's. A stall that affects only the stream, not the client's other connections, would leave fallback reads working, but the stale-hit times would be the same.

## MongoDB server contention

`development/research/server_contention/run.py` asks whether stream work slows other operations on a busy server. The replica set was limited to one CPU and held 1,000 documents. Closed-loop reader processes ran `find_one({"value": n})` on the unindexed `value` field, a collection scan that makes the server CPU the bottleneck. Calibration without writes reached 51% of the CPU with one reader and 99.7% with two, so every block used two readers. A writer thread aimed at 316 updates per second, one per 20 calibrated reads.

Four `CacheManager` instances, each with its own client and telemetry, first read the collection until they served a hit, which activated their database streams and registered the namespace; they served no reads afterwards. Each block warmed for 3 s and measured 30 s. Five pairs alternated the order of zero and four streams. After every block, each stream reported healthy and had invalidated exactly as many writes as the writer committed.

| Streams |     Reads/s | P50 / P95 / P99 latency, ms | Writes per block | `getMore`/s |
| ------: | ----------: | --------------------------: | ---------------: | ----------: |
|       0 | 3,455–3,811 |           0.38 / 0.68 / 8.0 |      6,901–7,278 |           0 |
|       4 | 2,428–2,828 |          0.43 / 0.84 / 14.1 |      4,434–5,286 |     522–620 |

Latency columns show medians of the five blocks. Paired, the four streams reduced read throughput by 24% (20–34%) and raised P95 latency by 22% (17–33%) and P99 latency by 63% (1–236%). The server ran at 100% of its CPU in both arms. The writer could not sustain 316 writes per second in either arm; the arms with streams completed about 30% fewer writes, so they also spent less CPU on writes and the read loss understates the stream work. At about 150 writes per second, each stream issued about one `getMore` per write.

Idle controls ran 60 s without reads or writes. Four streams added 0.027 CPU seconds per stream per minute (0.024–0.033), or about 0.05% of one CPU, and exactly 60 `getMore` commands per stream per minute, one per one-second await.

These cells describe one CPU-limited server at saturation with an expensive read and a high write rate. A server with spare CPU absorbs the same work as utilization.

## Shared-cache identity reads

`just benchmark-shared-cache` measured the installed wheel with four workers, 4,096 hot identities and 4 KiB documents against a replica set limited to two CPUs and 1 GiB, as [its guide](../../../../user/benchmarks/shared-cache.md#identity-read-workload) describes. Values are medians of three windows of 8,000 reads. The `--validate --disable-telemetry` run gives latency; the `--validate --diagnostics` run confirmed 8,000 hits per hot window, zero hits per cold window and zero bypasses everywhere, and gives memory.

| Workload | Model | Path        | Median / P95 / P99 µs | Measured CPU s | Total PSS MiB |
| -------- | ----- | ----------- | --------------------: | -------------: | ------------: |
| Hot      | Sync  | Direct      | 257.7 / 318.8 / 376.6 |           1.29 |         168.9 |
| Hot      | Sync  | Independent |     6.3 / 10.5 / 13.6 |           0.06 |         242.5 |
| Hot      | Sync  | Shared      |      6.0 / 8.2 / 10.0 |           0.05 |         241.4 |
| Hot      | Async | Direct      | 360.8 / 450.2 / 705.9 |           2.34 |         170.6 |
| Hot      | Async | Independent |      7.5 / 9.2 / 13.4 |           0.07 |         244.0 |
| Hot      | Async | Shared      |      6.7 / 8.7 / 11.1 |           0.06 |         242.8 |
| Cold     | Sync  | Direct      | 259.1 / 319.3 / 397.4 |           1.30 |         169.0 |
| Cold     | Sync  | Independent | 309.0 / 381.2 / 503.6 |           1.67 |         278.5 |
| Cold     | Sync  | Shared      | 328.7 / 412.1 / 545.8 |           1.99 |         288.2 |
| Cold     | Async | Direct      | 360.6 / 444.3 / 632.5 |           2.29 |         170.4 |
| Cold     | Async | Independent | 414.1 / 506.1 / 729.6 |           2.71 |         279.8 |
| Cold     | Async | Shared      | 434.1 / 539.0 / 781.7 |           3.07 |         289.6 |

A miss cost 50 µs (19%) sync and 54 µs (15%) async more than a direct read with process-local managers, and 70 µs (27%) and 73 µs (20%) with the shared manager. Hot MongoDB CPU fell from 0.47–0.51 s per window to zero; cold windows used 0.50–0.55 s against 0.47–0.52 s for direct reads. The shared owner occupied about 52 MiB.

### uvloop

`just benchmark-shared-cache --async-loop uvloop` repeated the async cold cells. Process-local misses took 390.3 µs against 414.1 µs with asyncio (−24 µs, −6%), direct reads 333.8 µs against 360.6 µs, and shared misses 400.5 µs against 434.1 µs. One run per loop; the asyncio run preceded the uvloop run by eight minutes.

## Stream-cost matrix

`just benchmark-stream-cost -- --direct-path-proxy` ran all twelve workloads in 8 s. Each samples 50–110 operations, so its CPU figures span tens of milliseconds. The balanced workloads compare raw and cached runs:

| Workload        | MongoDB CPU s raw → cached | Received bytes | Sent bytes | Cached hits |
| --------------- | -------------------------: | -------------: | ---------: | ----------: |
| Balanced, 200 B |       0.032 → 0.045 (+40%) |           +57% |       −11% |    13 of 50 |
| Balanced, 2 KB  |       0.036 → 0.050 (+40%) |           −55% |       −11% |    14 of 50 |
| Balanced, 20 KB |       0.033 → 0.056 (+71%) |           −95% |       −11% |    10 of 50 |

Like the [0.1.0 matrix](../../stream-cost/v1/summary.md), one run of these sizes cannot establish stable percentages. The concurrent-worker measurement below is the evidence for MongoDB CPU in a sustained workload.

## Process memory

`development/research/process_memory/measure.py run --scenarios small-entries large-keys --runs 5` measured fresh processes in seeded random order, as the [process memory report](../../process-memory/summary.md#reproduce) describes, with the `mongo:8.0.4-noble` image. Each cell filled 64,001 results of 59 bytes, 3.6 MiB of BSON, with limits disabled. Values are medians of five runs of cached minus direct PSS. Warm growth subtracts the difference already present at the baseline checkpoint, about 2.9 MiB, as the earlier report did.

| Filters                       | API   |      Warm ΔPSS, MiB | Baseline ΔPSS, MiB | Warm growth, MiB | Growth ÷ BSON | After close, ΔPSS MiB |
| ----------------------------- | ----- | ------------------: | -----------------: | ---------------: | ------------: | --------------------: |
| One field (`small-entries`)   | sync  |    40.7 (40.6–40.8) |                2.9 |             37.8 |          10.5 |        9.3 (8.2–10.3) |
| One field (`small-entries`)   | async |    40.1 (39.8–40.2) |                2.9 |             37.2 |          10.3 |      13.5 (12.5–15.2) |
| 48-value `$in` (`large-keys`) | sync  | 264.6 (263.8–265.1) |                2.9 |            261.7 |          72.7 |      13.7 (12.5–14.3) |
| 48-value `$in` (`large-keys`) | async | 264.4 (263.9–265.2) |                2.8 |            261.6 |          72.7 |      22.7 (17.3–24.3) |

The native-core campaign measured 37.7 MiB and 261.8 MiB of warm growth for the same shapes, and the later native-internals campaign 38.18 MiB and 262.39 MiB; the current revision matches both within 1 MiB. The run took 27 minutes.

## Read-latency chart

`just latency-chart "Atlas M0"` measured 115 µs for a direct local read (`read_heavy-small`), 63.5 ms for a direct Atlas M0 read and 7.47 µs for a cached hit, and regenerated the chart in the README and the benchmark guide.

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

Vary `--manager` and `--target`, and use `--poll-interval 0` for the unpaced reader. Each local run takes about a minute and each 600-write remote run about five.

Stall, contention and the retained harnesses:

```bash
uv run -- python -m development.research.stream_stall.run --output-dir /tmp/agents/stall
uv run -- python -m development.research.server_contention.run --output /tmp/agents/server-contention.json
just benchmark-shared-cache -- --output /tmp/agents/shared-cache.json --validate --disable-telemetry
just benchmark-shared-cache -- --output /tmp/agents/shared-cache-resources.json --validate --diagnostics
just benchmark-shared-cache --async-loop uvloop -- --output /tmp/agents/shared-cache-uvloop.json --validate --disable-telemetry --models async --workloads cold
just benchmark-stream-cost -- --output-dir /tmp/agents/stream-cost --direct-path-proxy
just latency-chart "Atlas M0"
uv run -- python -m development.research.process_memory.measure run --image docker.io/library/mongo:8.0.4-noble --runs 5 --scenarios small-entries large-keys --output /tmp/agents/process-memory.json
uv run -- python -m development.research.process_memory.measure summarize /tmp/agents/process-memory.json
```

The stall run takes about 17 minutes, the contention run about 17 minutes, each shared-cache run about two minutes, and the stream-cost matrix seconds; a single stream-cost workload took 3 s.

## Limits

One host and one hosted deployment; the hosted deployment is a shared free tier whose latency varies. The staleness reader polls one document from one thread, so it does not show how an application's own request handling delays its stream. The stall experiment induces one failure, a proxy that stops forwarding; other failures, such as a server that keeps responding to heartbeats while its stream stalls, can behave differently. The contention test uses one expensive query shape at saturation.
