# Tasks

## 1. Writing guideline

- [x] 1.1 Add a bullet to `CONTRIBUTING.md#writing-guidelines` that applies the ADDED requirements in `specs/public-library-documentation/spec.md` to anyone editing public documentation, `--help` text or `context7.json` (design D1). Verify with `just lint`.

## 2. Campaign setup

- [x] 2.1 Create the campaign report (design D5) with an environment section: campaign revision (`git rev-parse HEAD` at the branch point), CPU model and logical CPUs, kernel, glibc, Python, PyMongo, MongoDB image and container limits, and the Atlas tier, region and server version (`buildInfo`). Run `just build` and verify that `dist/client_query_cache-<version>-cp314-abi3-manylinux_2_28_<arch>.whl` exists.
- [x] 2.2 Time one stream-cost workload with `just benchmark-stream-cost -- --output-dir /tmp/agents/evidence/stream-cost-smoke --direct-path-proxy --workload read_heavy-small`, extrapolate the full matrix from the workload list in `--help`, and record the estimate in the report's reproduction section.

## 3. Application-observed staleness (design D3)

- [x] 3.1 Add a research driver under `development/research/staleness_window/` implementing design D3 with `--manager local|shared`, `--target local|remote`, `--writes`, `--write-interval` and `--poll-interval`. `--target local` starts a disposable replica set through `development/scripts/testcontainers-bridge.sh` as the other harnesses do; `--target remote` reads `REAL_MONGODB_URI` (run with `uv run --env-file .env`). Write every read and write event to one JSON file and print the report figures listed in design D3, with P50, P95, P99, maximum and the share above 10, 100 and 1,000 ms for the conditional distribution. Unit-test the write classification with parametrized event sequences covering each class, the superseded attribute combined with each class, and the residency exclusion, and add one integration test that runs five writes against the disposable replica set and checks that all five are classified. Verify with `just pytest -- tests/benchmark -k staleness_window`.
- [x] 3.2 Run the local target for both managers with poll intervals 0 and 1 ms, 1,000 writes each at a 50 ms interval. Run the remote target first with 100 writes at a 500 ms interval; if Atlas reports no throttling errors, repeat with 600 writes. Record the results, run dates and commands in the report.

## 4. Silent-stall recovery (design D4)

- [x] 4.1 Add a research driver under `development/research/stream_stall/` implementing design D4 with `FaultableProxy`, variants `local-default`, `local-timeoutms` (`timeoutMS=2000`), `local-sockettimeout` (`socketTimeoutMS=5000`) and `shared-default`, and five repetitions per variant. Add one integration test that runs one `shared-default` repetition and asserts that hits stop within 3.5 s of the pause while the worker's direct reads keep succeeding. Verify with `just pytest -- tests/benchmark -k stream_stall`.
- [x] 4.2 Run all variants and record, per repetition, the times and censoring kinds from design D4 and the PyMongo log events around the time hits stopped. If a `CacheManager` variant has a censored stale-hit observation or stale hits lasting more than 30 s (censored or slow fallback reads alone do not qualify), open a GitHub issue that proposes a stall safeguard with these measurements (design Non-Goals) and link it from the report.

## 5. Retained harness measurements

- [x] 5.1 Run `just benchmark-shared-cache -- --output /tmp/agents/evidence/shared-cache.json --validate --disable-telemetry` for latency and `just benchmark-shared-cache -- --output /tmp/agents/evidence/shared-cache-resources.json --validate --diagnostics` for CPU and memory, as `docs/user/benchmarks/shared-cache.md#reproduce` prescribes. Record the hot and cold tables and confirm that cold windows report zero hits.
- [x] 5.2 Run `just benchmark-shared-cache -- --output /tmp/agents/evidence/shared-cache-find40.json --validate --disable-telemetry --method find --result-documents 40 --document-bytes 256 --samples 1024 --workloads cold`; the default 4 KiB documents exceed the replica set's memory for 40-document cold results. Confirm zero hits, then record the miss cost of the independent and shared paths against the direct path in microseconds and as a ratio.
- [x] 5.3 Run the concurrent-worker steady phase and analysis with the commands in `docs/development/research/concurrent-worker-workload.md#reproduce`, writing to `.cache/benchmark-reports/concurrent-worker-workload/steady-2026-12.json`, and record latency, worker and MongoDB CPU, memory, hit share and server-to-client lag.
- [x] 5.4 Run the full `just benchmark-stream-cost -- --output-dir /tmp/agents/evidence/stream-cost --direct-path-proxy` matrix and record per-workload MongoDB CPU, bytes and hit share for direct and cached paths.
- [x] 5.5 Run the process-memory measurement with the reproduction command in `docs/development/reports/process-memory/summary.md` and record added process memory against stored BSON for short and long filters.
- [x] 5.6 Run `just latency-chart "Atlas M0"` and verify that `git diff --stat` shows both chart SVGs and the alternative text in `README.md` and `docs/user/benchmarks/index.md` updated.
- [x] 5.7 Run `just benchmark-shared-cache --async-loop uvloop -- --output /tmp/agents/evidence/shared-cache-uvloop.json --validate --disable-telemetry --models async --workloads cold` and the matching asyncio run from 5.1, and record the process-local miss latency difference.

## 6. MongoDB server impact (design D7)

- [x] 6.1 Add a research driver under `development/research/server_contention/` implementing the contention comparison in design D7 against a disposable replica set limited to one CPU. Calibrate once the closed-loop direct-read concurrency that reaches about 90% of the container's CPU and an absolute write rate of one write per 20 calibrated foreground reads per second; then run five alternating blocks each with 0 and 4 streams at those fixed settings, initializing the managers as design D7 prescribes, plus five alternating idle-control blocks with 0 and 4 streams and no reads or writes. Add one integration test that runs one short block per arm and checks that both arms record throughput, latency and server CPU, and that every stream invalidated every write. Verify with `just pytest -- tests/benchmark -k server_contention`.
- [x] 6.2 Record the foreground throughput and P95/P99 changes, the idle-control CPU seconds and `getMore` operations per stream per minute, and the aggregate incremental MongoDB CPU from tasks 5.3 and 5.4. Record the infrastructure-cost conditions from design D7 with links to MongoDB's official Atlas billing documentation.

## 7. Guides

- [x] 7.1 Add the freshness section to `docs/user/usage/consistency.md` (design D6) from tasks 3.2, 4.2 and 5.3, and link the invalidation-lag gauge in `docs/user/operations/monitoring.md#opentelemetry-metrics` as the operator metric.
- [x] 7.2 Add the cost section to `docs/user/benchmarks/index.md` (design D6) from tasks 5.1–5.4, 5.7 and 6.2. Replace the superseded numbers in `docs/user/benchmarks/index.md#multiple-workers-with-concurrent-writes`, `docs/user/benchmarks/shared-cache.md`, `docs/user/benchmarks/stream-cost.md`, `docs/user/operations/deployment.md#memory-beyond-the-cache-budget` and `docs/user/getting-started/asyncio.md#optional-uvloop`.
- [x] 7.3 Rewrite the remaining passages listed in the design's Context table and the magnitude in `docs/user/usage/selective-invalidation.md#costs-and-limitations`. Keep each correctness warning and link the canonical section; verify `context7.json` with `prek run check-jsonschema --files context7.json`.
- [x] 7.4 Add a one-line link to the campaign report at the top of `docs/development/reports/stream-cost/v1/summary.md`, `docs/development/research/concurrent-worker-workload.md`, `docs/development/reports/process-memory/summary.md` and the `find-cost` section of `docs/development/research/invalidation-scope.md`.
- [x] 7.5 Run `rg -n -i 'overhead|slow|delay|stale|old value|costs? more|lag|expensive|outweigh|guarantee|cpu' README.md docs/user context7.json` and verify that every performance or freshness claim it finds meets the ADDED requirements. Verify with `just docs-build` and `just lint`.

## 8. Code Quality

- [x] 8.1 Scan every edited or added test file, including its pre-existing tests, and apply the "Writing tests" guidelines from `CONTRIBUTING.md`, including parametrization.
- [x] 8.2 Confirm that no new docstrings or code comments were added.

## Workflow follow-up

- Rebase PR #624 onto `main` after this change merges and point its freshness and cost answers to the sections from 7.1 and 7.2.
