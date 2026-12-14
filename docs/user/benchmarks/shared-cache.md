# Shared-cache workloads

The [collection-read comparison](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/development/reports/shared-worker-cache/collection-reads.md) covers filtered reads, aggregation, counts and distinct values, including cold misses, larger results and concurrent writes.

## Identity-read workload

The reproducible harness in [`development/benchmarks/public_shared_cache.py`](https://github.com/alessio-locatelli/client-query-cache/blob/main/development/benchmarks/public_shared_cache.py) measures the public APIs against direct majority reads and independent process-local caches. It starts a disposable MongoDB replica set and four spawned workers, using 4,096 hot identities and approximately 4 KiB documents. Cold windows use distinct seeded identities per worker.

Each of three repetitions rotates path order. Workers warm before a shared start barrier; memory is sampled with managers and mappings still attached. Each worker completes 2,000 measured reads per window. Latency measures each read; CPU is recorded both during the measured reads and including warmup and owner startup, and proportional set size (PSS) apportions shared pages. The shared owner uses a 64 MiB cache budget, 80 MiB arena and 16,384 slots; independent managers use their default 64 MiB budget each. Both the hot set and the combined warm and cold entries fit these configurations. These finite windows describe this workload, rather than establish a universal P99 guarantee or general research qualification.

Shared-path windows record the owner's effective capacities and telemetry setting in `shared_cache_config`; other paths record `null`.

## Release measurements

Measured on 2026-12-14 using the installed 1.1.0 portable wheel, CPython 3.15.2, PyMongo 4.20.3, an AMD Ryzen 3 210 with eight logical CPUs, Fedora 45 with Linux kernel 7.3.8 and glibc 2.44. MongoDB used the repository's pinned `mongo:9.0.8` image in a disposable replica set limited to two CPUs and 1 GiB. Tests and builds were stopped during measurement. Latency comes from a run with `--validate --disable-telemetry`; memory comes from a second run with `--validate --diagnostics`, which also confirmed every hit and miss. Results below are medians of the three window statistics; each window contains 8,000 reads across four workers. CPU and PSS sum the workers and shared owner, excluding MongoDB and the harness parent. The measured CPU columns include worker memory sampling. The [campaign report](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/development/reports/documentation-evidence/2026-12/summary.md#shared-cache-identity-reads) records the environment and reproduction.

### Hot reads

| Model | Path        | Median µs | P95 µs | P99 µs | Measured CPU seconds | Total PSS MiB |
| ----- | ----------- | --------: | -----: | -----: | -------------------: | ------------: |
| Sync  | Direct      |    257.67 | 318.82 | 376.60 |                 1.29 |         168.9 |
| Sync  | Independent |      6.29 |  10.46 |  13.57 |                 0.06 |         242.5 |
| Sync  | Shared      |      5.99 |   8.18 |   9.99 |                 0.05 |         241.4 |
| Async | Direct      |    360.82 | 450.21 | 705.85 |                 2.34 |         170.6 |
| Async | Independent |      7.51 |   9.21 |  13.44 |                 0.07 |         244.0 |
| Async | Shared      |      6.67 |   8.67 |  11.10 |                 0.06 |         242.8 |

Every cached hot window recorded 8,000 hits and no MongoDB CPU. Shared and independent hits were within 1 µs of each other at the median and about 98% lower than direct reads. Sharing reduced active database streams from four to one; direct reads used none. Total PSS includes the shared owner, about 52 MiB in hot windows. At this worker count and working-set size, removing duplicate documents pays for that additional process: combined worker and owner memory is nearly equal.

### Cold reads

| Model | Path        | Median µs | P95 µs | P99 µs | Measured CPU seconds | Total PSS MiB |
| ----- | ----------- | --------: | -----: | -----: | -------------------: | ------------: |
| Sync  | Direct      |    259.09 | 319.33 | 397.36 |                 1.30 |         169.0 |
| Sync  | Independent |    308.97 | 381.17 | 503.55 |                 1.67 |         278.5 |
| Sync  | Shared      |    328.72 | 412.12 | 545.76 |                 1.99 |         288.2 |
| Async | Direct      |    360.63 | 444.32 | 632.45 |                 2.29 |         170.4 |
| Async | Independent |    414.11 | 506.14 | 729.62 |                 2.71 |         279.8 |
| Async | Shared      |    434.10 | 539.00 | 781.67 |                 3.07 |         289.6 |

Cold windows recorded zero hits, so every read paid for a miss. A miss took 50–54 µs (15–19%) longer than a direct read with independent caches and 70–74 µs (20–27%) longer with sharing, and used more worker CPU. Sharing adds owner work to every miss. These results support using sharing for a reused hot set; measure miss-heavy applications before opting in.

The [completed identity study](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/development/reports/shared-worker-cache/v15/results.md) tests cold `_id` misses against the direct-read bounds of [issue #272](https://github.com/alessio-locatelli/client-query-cache/issues/272), and the [collection-read comparison](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/development/reports/shared-worker-cache/collection-reads.md) includes cold misses for the other shared read methods. Both measured development revisions with their own workloads.

Native implementation and profile attribution are in the [maintainer reference](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/development/shared-cache.md#profile-attribution-for-the-public-release-workload).

## Reproduce

Use a Linux checkout with the [development prerequisites](https://github.com/alessio-locatelli/client-query-cache/blob/main/CONTRIBUTING.md#prerequisites) and a working container runtime:

- **Toolbx or Distrobox with host Podman:** first run `just enable-podman-socket`, as described in [Validate changes](https://github.com/alessio-locatelli/client-query-cache/blob/main/CONTRIBUTING.md#validate-changes). The benchmark recipe connects through the host Podman socket.
- **Directly on Ubuntu or another Linux host with Docker:** start Docker and ensure your account can access its API. The recipe preserves `DOCKER_HOST` when set and otherwise uses the default Docker socket. See [Docker's Linux post-installation guidance](https://docs.docker.com/engine/install/linux-postinstall/) for access configuration.

The benchmark starts and removes its own MongoDB replica set with CPU and memory limits. You do not need `podman compose up` or `docker compose up`. An existing MongoDB server is not used: the workload resets its benchmark database and measures MongoDB-container CPU.

Build the checkout's wheel, then run the installed artifact:

```bash
just build
just benchmark-shared-cache -- \
  --output /tmp/agents/shared-cache-performance.json
```

The recipe selects the wheel for the checkout's version and running architecture, installs it in an isolated environment, and uses the repository's selected Python. Set `UV_PYTHON` to select another supported Python for matched comparisons. This measures the current checkout. To repeat the recorded measurements, build from a `v1.1.0` checkout.

The asynchronous workers use standard asyncio by default. To compare uvloop, use `just benchmark-shared-cache --async-loop uvloop -- --output /tmp/agents/shared-cache-uvloop.json`, keeping all other settings identical. The recipe installs uvloop when selected. Put harness arguments after `--`. See the [optional uvloop guidance](../getting-started/asyncio.md#optional-uvloop) for the workloads covered by the evidence.

Use `--validate --disable-telemetry` for matched measurements with production-default telemetry settings. Owner and group CPU from this mode may omit queued admission work and cannot establish a CPU saving. For a separate resource comparison, use `--validate --diagnostics` with telemetry enabled: shared cold windows verify completed admissions before sampling final owner CPU and reconcile worker counts afterward. Foreground latency and admission-drain time are reported separately; compare CPU only between runs with matching telemetry and accounting scopes.

The harness accepts no production URI and writes only to its disposable replica set. Raw timing output is untracked.
