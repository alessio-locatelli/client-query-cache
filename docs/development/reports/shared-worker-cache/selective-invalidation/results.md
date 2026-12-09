# Shared selective invalidation

This assessment addresses [issue #339](https://github.com/alessio-locatelli/client-query-cache/issues/339). Shared collection results are removed after every write to their collection, including writes that cannot change them. Process-local managers can retain eligible results through such writes with [selective invalidation](../../../selective-invalidation.md). This report asks whether the same policies would pay for themselves in the shared owner.

## Registered plan

The cases, expected benefit and decision rule below were committed before any measurement.

### Approach

A shared policy can at most retain every hot result through writes that cannot affect it. Writing the same documents to a sibling collection in the same database measures that limit without a shared implementation: the owner's database stream delivers the same events, MongoDB does the same write work, and the read collection is never invalidated. This **ceiling** omits three costs of a real policy:

- Projected hints. The [process-local measurements](../../../selective-invalidation.md#costs-and-acceptance) add 35 bytes per insert event and 47 bytes per update event, and 36–67 µs of client CPU per update, including 29 µs of additional routing.
- Group metadata, bounded at 1,024 groups per core.
- The cross-worker admission fence, which counts every write to the namespace. A shared policy can keep that fence conservative; it affects misses that overlap a write and not hot hits.

A shared owner pays the first two once per event, not once per worker, so the process-local per-event costs bound them.

Process-local managers with the same policy show what workers can already obtain from each worker's own stream.

### Workload

The [shared harness](../../../../../development/benchmarks/public_shared_cache.py) reuses the [concurrent-write configuration](../collection-reads.md#concurrent-writes-at-a-matching-read-rate): four spawned workers, 32 hot groups of eight 256-byte documents, 2,000 requested reads per second and one write every 20 ms. Each worker performs 1,024 reads, so each window lasts about two seconds and has about 100 writes. Every configuration runs three repetitions of both APIs; the harness rotates path order within each invocation.

| Scenario                            | Reads                          | Writes                                                         | Policy                                |
| ----------------------------------- | ------------------------------ | -------------------------------------------------------------- | ------------------------------------- |
| Inserts into unrelated partitions   | `find()` and `count_documents` | Each insert adds a document to a new group outside the hot set | `insert_partition_field="group"`      |
| Updates outside the count predicate | `count_documents`              | `$inc` of `revision` on one hot-group document                 | `update_dependencies_for_counts=True` |
| Ineligible control                  | `find()`                       | The same updates                                               | `update_dependencies_for_counts=True` |

Every scenario measures direct PyMongo reads, conservative process-local caches and the conservative shared cache in one invocation, process-local caches with the policy in a second, and the shared ceiling in a third. The control has no ceiling: no policy retains a `find()` result through an update, so the conservative shared result is also the best a shared policy can achieve. Its process-local policy cells measure what a configured policy costs a workload it cannot help.

### Expected benefit and decision rule

For each targeted cell (scenario, read method and API), compare the median of three repetitions for the shared ceiling against the conservative shared cache. Total CPU sums workers, owner, the harness process with its writer, and MongoDB.

1. The ceiling reaches at least 80% hits.
2. The ceiling uses at most 75% of the conservative shared total CPU.
3. The ceiling halves median latency and does not raise P99 latency.
4. The omitted per-event costs, taken as 67 µs and 47 bytes per write, are less than 10% of the CPU the ceiling saves at the measured write rate.

A policy whose targeted cells all pass justifies a shared implementation; otherwise the policy is deferred. Expected outcome: ceilings above 95% hits, 40–70% less total CPU and 80–95% lower median latency than the conservative shared cache in both targeted scenarios, with process-local policies reaching similar hit rates. In the control, the process-local policy should leave hit rates unchanged at a small CPU cost.

## Ceiling results

Measured on 2026-12-09 with the release wheel of 1.0.0 ([`c4e2ae78`](https://github.com/alessio-locatelli/client-query-cache/commit/c4e2ae7811495e95e67b0c4409febe56d831bebe)), CPython 3.15.2, PyMongo 4.20.2, Fedora 45, Linux 7.3.8, glibc 2.44 and an AMD Ryzen 3 210 with eight logical CPUs. The harness ran the pinned MongoDB 9.0.8 replica set, limited to two CPUs and 1 GiB. Every caching window recorded zero bypasses. Raw output remains untracked.

The writer sleeps 20 ms after each write completes, so windows completed 22–85 writes, 11–42 per second, rather than the planned 100. Conservative shared windows completed 40–77 writes. Hits and latency below are medians of three windows; total CPU also shows the range.

| Reads / writes              | API   | Shared → ceiling hits | Median µs shared → ceiling | P99 µs shared → ceiling |        Total CPU s shared → ceiling |
| --------------------------- | ----- | --------------------: | -------------------------: | ----------------------: | ----------------------------------: |
| `find()` / inserts          | sync  |           0.5% → 100% |                  897 → 178 |             1,887 → 359 | 3.55 (3.44–3.84) → 1.06 (0.91–1.19) |
| `find()` / inserts          | async |           7.0% → 100% |                1,145 → 183 |             2,723 → 407 | 4.88 (4.68–5.34) → 1.37 (1.24–1.41) |
| `count_documents` / inserts | sync  |           0.7% → 100% |                   892 → 55 |             1,541 → 196 | 3.55 (3.46–3.79) → 0.57 (0.52–0.58) |
| `count_documents` / inserts | async |           7.2% → 100% |                 1,156 → 66 |             2,816 → 190 | 4.97 (4.67–6.00) → 0.80 (0.76–0.98) |
| `count_documents` / updates | sync  |           0.9% → 100% |                   885 → 96 |             1,866 → 210 | 3.70 (3.22–3.79) → 0.74 (0.69–0.82) |
| `count_documents` / updates | async |           7.9% → 100% |                 1,152 → 90 |             2,209 → 192 | 4.80 (4.40–4.82) → 1.01 (0.86–1.08) |

Every targeted cell passes all four criteria. Write counts were not matched: in three cells the ceiling's median windows completed 5–27% fewer writes than the conservative shared cache's. Scaling the ceiling's entire total CPU up by that ratio, which overstates the cost of the missing writes, leaves it at 16–32% of the conservative shared CPU, so criterion 2 holds; latency at 100% hits does not depend on the write count. The production criteria use a fixed write schedule instead. The ceiling uses 16–30% of the conservative shared total CPU and 6–20% of its median latency. Criterion 4's estimate of the reusable policy processing comes to at most 6 ms of CPU per window against 2.5–4.2 s saved, and to at most 4 KB of stream traffic. Contrary to the plan's statement that the process-local costs bound a shared owner's, this estimate excludes shared-specific work that neither measurement contains, such as checking retained published results on every write, whose cost grows with the retained results. Combined worker and owner PSS was about 209 MiB with or without writes to the read collection.

The same workloads with process-local managers show what each policy already does without sharing:

| Reads / writes              | API   | Process-local hits without → with policy | Median µs with policy | Total CPU s with policy | PSS MiB process-local / shared |
| --------------------------- | ----- | ---------------------------------------: | --------------------: | ----------------------: | -----------------------------: |
| `find()` / inserts          | sync  |                              2.2% → 100% |                   175 |                    1.28 |                      169 / 209 |
| `find()` / inserts          | async |                              0.5% → 100% |                   179 |                    1.62 |                      170 / 210 |
| `count_documents` / inserts | sync  |                              0.5% → 100% |                    78 |                    0.82 |                      169 / 209 |
| `count_documents` / inserts | async |                              0.4% → 100% |                    82 |                    1.14 |                      170 / 210 |
| `count_documents` / updates | sync  |                              0.6% → 100% |                    89 |                    0.80 |                      169 / 209 |
| `count_documents` / updates | async |                              0.7% → 100% |                    86 |                    1.29 |                      170 / 210 |

With 32 hot keys and four workers, the shared owner adds about 40 MiB rather than saving memory, as in the [collection-read study](../collection-reads.md#new-methods-without-writes). Process-local policies already reach full hit rates here, at 0.06–0.34 s more total CPU than the ceiling because every worker reads and routes its own stream. A shared policy is worth most where sharing already is: large working sets that would otherwise be held by every worker.

In the `find()` control under updates, the process-local policy left hits at 0.5–1.2%, against 0.5–0.6% without it. Its total CPU was 2.79 s (sync) and 3.95 s (async), against 3.51 s and 4.07 s without it; the difference is within the windows' variation. The conservative shared cache reached 0.4–7.0% hits, matching the historical measurements.

### Decision

Both policies justify a shared implementation. The ceiling is an upper bound on retained reads, not evidence of the implementation's costs, which the production acceptance criteria below decide.

### Reproduce

Build the release wheel with `just build`, then run each configuration from this checkout with a new output path. The common arguments are:

```bash
common=(--workloads hot --samples 1024 --hot-keys 32 --result-documents 8 --document-bytes 256 --read-rate 2000 --write-interval 0.02 --repetitions 3)
just benchmark-shared-cache -- "${common[@]}" --method find --write-operation insert --paths direct independent shared --output /tmp/agents/insert-find-base.json
just benchmark-shared-cache -- "${common[@]}" --method find --write-operation insert --paths independent --selective insert --output /tmp/agents/insert-find-local.json
just benchmark-shared-cache -- "${common[@]}" --method find --write-operation insert --write-collection unrelated --paths shared --output /tmp/agents/insert-find-ceiling.json
```

Repeat the three insert commands with `--method count_documents`. For updates, use `--method count_documents` and `--selective counts`, omitting `--write-operation`. For the control, use `--method find` and `--selective counts` with only the first two commands.

## Production acceptance

These criteria were committed before the implementation was measured. Each policy is accepted independently.

### Conditions

Measurements compare release wheels of the implementation and of `main` with the harness and workload of the [registered plan](#workload), unless a cell states otherwise. Writes follow a fixed 50-per-second schedule instead of pausing after each write. Compared cells must complete numbers of writes within 10% of each other, or the cell is repeated, and per-write costs divide by completed writes. Besides latency, hits and CPU, each measured window records owner and worker CPU separately, owner and worker PSS, and the number of worker requests to the owner. A separate instrumentation run of each cell, whose CPU and latency are discarded, adds a harness-side stream with the owner's pipeline and records the logical BSON bytes of the events it delivers. Request counts and logical event bytes are reported separately; neither is a measurement of transferred bytes, which these runs do not measure.

### Criteria

1. **Benefit.** In each targeted cell of the policy, the shared cache with the policy reaches at least 80% hits, uses at most 75% of the total CPU and at most half the median latency of the same wheel without a policy, and does not raise P99 latency.
2. **Ineligible reads.** With the policy configured, `find()` under updates uses at most 5% more total CPU than without it. The owner CPU per write is reported.
3. **Unconfigured sibling.** Reads of an unconfigured collection, while the policy's own write kind goes to a configured sibling in the same database, use at most 5% more total CPU than with no policy, and the pipeline's events grow by at most 64 bytes per write.
4. **Retained results.** With one `count_documents` result retained in each of the 1,024 selective groups and inserts into unrelated partitions, the owner CPU per write, measured against an equal window without writes, is at most 200 µs, or 1% of one CPU at 50 writes per second.
5. **No regression without policies.** Without a policy, hot `find()` and `count_documents` reads, with and without update writes, show no reproducible slowdown in median latency or total CPU against `main` with the wheel order alternating. A cell where all three implementation repetitions are worse than all three `main` repetitions is reproducible.
6. **Shared advantage.** For 512 groups of eight 1 KiB documents and `find()` under inserts into unrelated partitions, the shared cache with an 8 MiB budget and the insert policy reaches at least 80% hits and uses less total CPU than four process-local managers with the same policy and 2 MiB each. The working set fits the shared budget but not a process-local one, so both paths warm with a single pass instead of requiring full residency.

A policy that fails criterion 1 is not shipped. A failure of criteria 2–4 needs investigation and the maintainer's approval of the measured cost. A failure of criterion 5 must be fixed. A failure of criterion 6 is reported and discussed before merging.
