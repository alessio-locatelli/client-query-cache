# Development documentation

Start with [CONTRIBUTING](../../CONTRIBUTING.md) for the development environment and validation commands.

- [Architecture](architecture.md): process-local cache storage, read classification, and invalidation design.
- [Cache manager decision](decisions/keep-explicit-cache-managers.md): why public process-local and shared managers remain explicit.
- [Shared-cache internals](shared-cache.md): native capacity bounds, memory accounting and profile attribution.
- [Stream-cost benchmark protocols](stream-cost-benchmarks.md): report accounting, retained studies and reproduction commands.
- [Performance regression guard](performance-regression-guard.md): measurements and maintainer review policy.
- [Memory regression tests](memory-regression-tests.md): opt-in allocation checks, calibration, and failure traces.
- [Documentation evidence campaign, December 2026](./reports/documentation-evidence/2026-12/summary.md): staleness after acknowledged writes, server contention, and the refreshed figures the public guides cite.
- [Silent change-stream stalls](./reports/stream-stall/summary.md): how long hits continue and how managers recover when a stream stops receiving responses.
- [Native migration constraints](./reports/native-internals/results.md): measured boundaries of the November 2026 move to Rust and the parts kept in Python.
- [Shared find preparation](./reports/shared-worker-cache/current-costs/results.md): the retained query encoder and the rejected family-selection designs.
- [Shared selective invalidation](./reports/shared-worker-cache/selective-invalidation/results.md): the registered ceiling, production acceptance and the policies that shipped for shared caches.
- [Read-through collection adapter evaluation](./research/read-through-collection-adapter-evaluation.md): why cached reads stay on explicit views instead of a transparent collection wrapper.
- [Hyperopt integration feasibility](./research/hyperopt-integration-feasibility.md): why the MongoTrials backend cannot serve as an example with supported PyMongo releases.
- [Worker fault recovery constraint](./reports/worker-fault-recovery/research-outcome.md): why quantitative recovery-time measurements remain pending.
- [Process memory measurements](./reports/process-memory/summary.md): cached versus direct process memory by entry shape, retention after release, and reproduction guidance.
- [Parallel test execution](parallel-test-execution.md): worker defaults, coverage, diagnostics, and serial troubleshooting.
- [Concurrency stress tests](concurrency-stress-tests.md): mixed CRUD, admission and recovery races, and longer local runs.
- [PyPI publishing setup](pypi-publishing-setup.md): repository and release setup.
- [CI validation caches](ci-validation-caches.md): validation tools, reusable state, and the tracked documentation tooling issue.
- [Executable version updates](executable-version-updates.md): update ownership and validation.
- [Causal invalidation barrier decision](decisions/defer-causal-invalidation-barrier.md): the deferred API and reopening criteria.
- [README chart path decision](decisions/repository-relative-readme-chart.md): why the README chart uses repository-relative paths and is broken on PyPI.
- [Latency chart composition decision](decisions/latency-chart-composition.md): why the chart shows one cached-read bar measured on a busy CPU.
- [Causal invalidation barrier research](./research/causal-invalidation-barrier.md): provenance, findings, and reproduction guidance.
- [Shared invalidation research](./research/shared-invalidation-feasibility.md): multi-process measurements, coordination assessment, and reproduction guidance.
- [Shared worker cache research](./research/shared-worker-cache-feasibility.md): shared-storage prototype, screening verdict, bottleneck attribution, and reproduction guidance.
- [Concurrent worker workload research](./research/concurrent-worker-workload.md): direct reads versus per-worker managers under concurrent writes, with latency, CPU, memory, and invalidation-lag estimates and reproduction guidance.
- [Invalidation scope research](./research/invalidation-scope.md): anchored reads under interleaved writes, modeled alternatives, and miss-cost follow-ups.
- [Stream-assisted invalidation evaluation](./research/stream-assisted-invalidation.md): measured read savings, projection/routing costs and default-policy decisions.

Published library guides live in [docs/user](../user/index.md).
