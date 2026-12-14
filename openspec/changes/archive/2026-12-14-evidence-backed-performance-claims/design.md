# Design

## Context

The requirements are in `specs/public-library-documentation/spec.md`; the motivation is in `proposal.md`. This table is the single inventory of claims, their evidence, and the task that refreshes or retains it.

| Claim (where)                                                                                                                                                                                                                                     | Evidence today                                                                                                                             | Plan                                                                                               |
| ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------- |
| Cached reads can be stale, "no fixed expiry or guaranteed maximum delay" (`README.md`, `docs/user/index.md`, `usage/consistency.md`, both quick starts, `should-you-use-this.md`, `use-cases.md`, `examples/fastapi-minimal.md`, `context7.json`) | Concurrent-worker study, revision `23a6fb7`, 2026-10-11: server-to-client lag P50 about 6 ms, P95 about 9 ms, local replica set            | Tasks 3, 5.3; the missing guarantee stays stated                                                   |
| Staleness when a stream stops silently                                                                                                                                                                                                            | Shared managers stop new hits 3 s after the owner's last successful poll (`operations/shared-cache.md`); `CacheManager` has no stall bound | Task 4                                                                                             |
| "Each miss costs more than a direct read" (`benchmarks/index.md`)                                                                                                                                                                                 | Invalidation-scope `find-cost`, 2026-10-17, harness since retired; shared-cache cold windows, 0.8.0                                        | Tasks 5.1, 5.2                                                                                     |
| Shared hot/cold latency, CPU, memory (`benchmarks/shared-cache.md`)                                                                                                                                                                               | 0.8.0 release measurements                                                                                                                 | Tasks 5.1, 5.2                                                                                     |
| MongoDB CPU "about 9% higher cached", latency, memory under concurrent writes (`benchmarks/index.md`)                                                                                                                                             | Concurrent-worker study, 2026-10-11; no contention or billing evidence                                                                     | Tasks 5.3, 6                                                                                       |
| Change-stream resource cost (`benchmarks/stream-cost.md`)                                                                                                                                                                                         | 0.1.0 historical matrix, before the native engine                                                                                          | Task 5.4                                                                                           |
| Await-time and compression conclusions (`benchmarks/stream-cost.md`)                                                                                                                                                                              | Decision studies, 2026-11; they justify defaults and cite no magnitudes                                                                    | Retained: re-running the await matrix takes about three hours and would not change a public figure |
| Memory beyond the cache budget (`operations/deployment.md`)                                                                                                                                                                                       | Process-memory report, historical revision                                                                                                 | Task 5.5                                                                                           |
| Latency chart: 103 µs local, 65.5 ms Atlas, 8.01 µs cached (`README.md`, `benchmarks/index.md`)                                                                                                                                                   | Regenerated 2026-11-01                                                                                                                     | Task 5.6                                                                                           |
| Idle CPU makes hits several times slower (`benchmarks/index.md`)                                                                                                                                                                                  | Latency chart decision record: 6–8 µs busy, 20–60 µs after idling                                                                          | Retained: depends on host power management, not library code                                       |
| Selective invalidation costs (`usage/selective-invalidation.md`)                                                                                                                                                                                  | Selective-invalidation report, 2026-12-10, current                                                                                         | Task 7.3 states its magnitude                                                                      |
| uvloop lowers miss latency (`getting-started/asyncio.md`)                                                                                                                                                                                         | Matched comparison without a stated magnitude or link                                                                                      | Task 5.7                                                                                           |

A real-server run on 2026-12-14 confirmed that the contributor's Atlas deployment (MongoDB 8.0, replica set, database change streams) and Atlas CLI metrics both work; it measured 8.5 µs cached and 62.0 ms direct median reads.

## Goals / Non-Goals

**Goals:**

- One measurement campaign whose results every rewritten claim can cite.

**Non-Goals:**

- Library behavior or public API changes. If the silent-stall experiment shows that `CacheManager` keeps serving hits for a long time, a GitHub issue proposes a stall safeguard like the shared owner's, and the guides keep stating that no bound exists.
- New CI gates or changes to the pass/fail rules of existing benchmarks.
- Historical reports: they stay as records; public guides stop citing superseded numbers.

## Decisions

### D1. Guideline lives in the contributor writing guidelines

`CONTRIBUTING.md#writing-guidelines` is what `AGENTS.md` already requires for every documentation edit.

- **`AGENTS.md` only.** Pro: always loaded by agents. Con: human contributors do not read it for writing rules, and the writing rules would be split across two files.
- **Separate guide.** Pro: room for examples. Con: one more file to discover for a one-paragraph rule.

Conclusion: the existing section reaches both audiences; nothing further is needed.

### D2. Refresh the changed evidence in one campaign

The specification makes material changes the refresh trigger. Since 2026-10-11, about 100 commits changed `src/`, including the removal of the Python cache engine, opt-in selective invalidation, stream-worker failure handling, and over 30 performance commits, so every row with a measurement task in the Context table can have changed. All measurements run on one host, from one revision (the branch point of this change), in one campaign, using the release wheel where the harness supports it.

- **Attribute each commit to each measured path and re-measure only the affected ones.** Pro: less host time. Con: the attribution is error-prone across a native-engine rewrite, and numbers from different dates and hosts cannot be compared with each other.
- **Keep old numbers with a caveat.** Con: the specification requires a refresh after material changes.

Conclusion: re-measure; host time is in `proposal.md` Impact. Task 2.2 times the longest run of unknown duration before committing the host.

### D3. Application-observed staleness after the writer's acknowledgement

A research driver measures, on one host clock, how long after a writer's acknowledged majority write a cached read can still return the previous value. This answers the application's question; the existing invalidation-lag samples answer a different one (server commit to invalidation) and remain the operator's monitoring metric. The guides keep the two apart.

Method:

- The writer increments a monotonically increasing revision field, so every returned document identifies the write it reflects.
- The reader polls its cached view, records the start and completion time and revision of every read, and classifies each read as a hit or a miss with a PyMongo command listener.
- Before each measured write, the reader confirms that the current revision is cached: its latest read was a hit returning that revision. A write without this confirmation is excluded and counted, so a cold cache cannot make the distribution look better.
- Each measured write is classified from the revisions the reader observes, without inferring when invalidation happened: **stale read observed after acknowledgement** (a read that started after the acknowledgement returned an older revision; the window is the completion of the last such read minus the acknowledgement time, a lower bound within the observation resolution) or **no stale read observed after acknowledgement** (the first read starting after the acknowledgement returned this or a later revision). A read that started before the acknowledgement may legitimately return the older revision, so it never counts as stale. A write whose classification the run could not complete, for example because the run ended first, is **incomplete** and counted separately.
- **Superseded** is a separate attribute, not a class: the reader's revisions moved from an older revision straight to a later one, so this revision itself was never returned. A superseded write keeps its class and window, because reads returning an older revision after its acknowledgement are still observed staleness.
- The output file stores consecutive reads with the same revision and outcome as one run with its first and last start and completion times and its count, because a reader without a poll interval completes millions of reads. A run keeps every time the classification uses.
- Write spacing is much longer than the expected window so that superseded writes are rare.
- The report states the observation resolution (poll interval plus read duration), the number of writes in each class and with the superseded attribute, the unconditional share of measured writes with a stale read observed after acknowledgement, and the distribution of windows conditional on that class, each with its denominator.

Alternatives:

- **The built-in invalidation-lag samples.** Pro: already implemented. Con: they measure server commit to invalidation and need a server-to-host clock offset whose uncertainty over a 60 ms round trip exceeds the effect.
- **Extend the real-server pytest benchmark.** Con: its specification limits it to under 20 seconds and to pass/fail checks.

Unknowns: whether polling delays the stream worker enough to lengthen the window (the driver compares two poll intervals), and whether Atlas M0 operation limits allow enough writes for stable percentiles (task 3.2 starts small).

### D4. Silent-stall recovery experiment

The experiment observes one induced failure: a change stream that stops delivering events without an error. It does not establish a worst case for all deployments.

It reuses `FaultableProxy` (`development/benchmarks/stream_cost/shared_cache/owner.py`), whose `pause()` stops forwarding while keeping connections open and is covered by `tests/benchmark/stream_cost/test_faultable_proxy.py`. A writer connects directly and keeps committing writes.

- **`CacheManager`:** the manager's client carries both its stream and its misses, so its whole client goes through the proxy, and a fallback read after hits stop may block too.
- **`SharedCacheManager`:** only the owner's client goes through the proxy; the worker's client stays direct and healthy.

The driver records the start, completion and outcome (hit with its revision, miss, or error) of every cached-view invocation, and PyMongo command-started events as supporting evidence. Server selection or connection checkout can block before a command-started event, so a missing event does not show that hits continue. The observed staleness is the completion of the last hit that returned a pre-stall revision. A later invocation that completes as a miss or error is fallback; one that is still unfinished at the deadline without a command-started event is **unresolved**, counted neither as a stale hit nor as fallback; a fallback read that blocks after its start is fallback latency, not staleness. The reader runs in a child process; the parent enforces a 120 s deadline and terminates it, so a read blocked inside PyMongo cannot hold the experiment. The report distinguishes two kinds of censoring: hits still returning pre-stall revisions at the deadline (staleness of at least the deadline), and a fallback or unresolved invocation still blocked at the deadline (latency of at least the time since its start; staleness is the last completed stale hit). `CacheManager` runs with PyMongo defaults and with `timeoutMS` and `socketTimeoutMS` variants; these are reported as observations of those settings, not as bounds, because the implementation does not tie staleness to client timeouts.

Alternatives:

- **Pause the MongoDB container.** Con: writes stop too, so no stale value can arise.
- **Firewall or `tc netem` rules.** Con: they need host network privileges and system changes, which this environment does not allow.
- **A new proxy.** Con: duplicates `FaultableProxy` and its tests.

Unknown: whether PyMongo's server monitor interrupts the in-flight change-stream `getMore` when heartbeats fail. The experiment establishes this.

### D5. One campaign report

Results go to `docs/development/reports/documentation-evidence/2026-12/summary.md`, with one environment section, one section per measurement, and reproduction commands. Public guides link to its sections.

- **Update each report family.** Pro: keeps related history together. Con: repeats the environment in six reports, and the guides would cite six dates.

Conclusion: one report; each superseded family report gets a one-line link to it.

### D6. Canonical sections hold the evidence

`usage/consistency.md` gets the freshness section; `benchmarks/index.md` gets the cost section, including MongoDB server impact. Other pages follow the summary rule in the specification.

- **Full tables on every page.** Con: duplicates figures that drift with each campaign.

Conclusion: nothing further is needed.

### D7. MongoDB CPU is described by its material impact

A CPU percentage alone does not tell a reader whether anything gets slower or more expensive. The cost section reports:

- **Idle stream cost:** server CPU seconds per stream per minute and `getMore` operations per second per stream, from an idle control with zero and with four `CacheManager` streams and no reads or writes, so readers can compare them with their own utilization and operation limits.
- **Contention:** whether stream work slows other operations on a busy server. A research driver runs a closed-loop direct-read load against a CPU-limited disposable replica set near saturation, with zero and with four `CacheManager` instances that hold database streams but serve no reads during the measured interval. Before each interval, each manager runs with telemetry enabled and performs one eligible read of the measured namespace, which activates its database stream and registers the namespace for invalidation; this initialization is excluded from the measured resource use. The foreground concurrency and the absolute write rate are calibrated once and held constant across both arms, and the driver checks that every stream stays healthy and invalidates every write during the measured interval. The comparison isolates stream work; the CPU that cache hits save is measured by task 5.3.
- **Aggregate incremental CPU:** for the retained workloads, the difference in total MongoDB CPU between direct and cached paths, reported as such. These harnesses cover whole workloads, so dividing the difference by writes or streams would not give a per-unit cost.
- **Infrastructure cost:** whether added CPU or operations change what a deployment pays depends on how it is hosted. The guide states the conditions under which it can (for example, needing a larger instance, or a plan with operation limits) and cites MongoDB's official Atlas billing documentation as one example, without estimating prices.

Alternatives:

- **Percentages only.** Con: the current wording, which readers cannot act on.
- **Price estimates.** Con: they depend on tier, region and contract, and cannot be verified here.

Unknowns: the saturation point and run-to-run noise of the CPU-limited replica set; task 6.1 calibrates both before the comparison.

## Risks / Trade-offs

- [The host is not dedicated] → Stop builds and tests during runs, use each harness's repetitions, and report ranges across repetitions.
- [Atlas M0 is a shared tier with variable latency and throttling] → Keep request rates low, record the date, region and tier, and present remote numbers as one deployment's example.
- [The Atlas CLI session expires during a run] → Bandwidth metrics are optional evidence; the harness logs the gap and the run continues.
- [New numbers are worse than current wording] → The guides report them as measured.
- [The latency chart changes the README] → The chart is regenerated by its existing recipe, so the README and the guide stay consistent.

## Migration Plan

Documentation-only for users. PR #624 rebases onto this change and cites its sections.
