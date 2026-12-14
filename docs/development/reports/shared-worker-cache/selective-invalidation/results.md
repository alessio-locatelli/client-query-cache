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

With 32 hot keys and four workers, the shared owner adds about 40 MiB rather than saving memory, as in the [collection-read study](../collection-reads.md#methods-without-writes). Process-local policies already reach full hit rates here, at 0.06–0.34 s more total CPU than the ceiling because every worker reads and routes its own stream. A shared policy is worth most where sharing already is: large working sets that would otherwise be held by every worker.

In the `find()` control under updates, the process-local policy left hits at 0.5–1.2%, against 0.5–0.6% without it. Its total CPU was 2.79 s (sync) and 3.95 s (async), against 3.51 s and 4.07 s without it; the difference is within the windows' variation. The conservative shared cache reached 0.4–7.0% hits, matching the [earlier collection-read measurements](https://github.com/alessio-locatelli/client-query-cache/blob/8317ae6387d7a57b6d08c4e7ff1a9c5b84a6de52/docs/development/reports/shared-worker-cache/collection-reads.md#concurrent-writes-at-a-matching-read-rate).

### Decision

The ceiling justified implementing both policies. The [production decision](#production-decision) records whether each one ships.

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

### Amended criterion 4

The criterion 4 above is the committed text. The first implementation checked every retained publication of a namespace with selective groups for validity on each write. Against an equal window without writes, it cost 600 µs (sync) and 665 µs (async) of owner CPU per write, so it failed criterion 4.

That baseline also charges the policy for work that a shared owner does for every change event of a configured database without any policy: it receives, decodes and routes the event. A matched run without a policy cost 255 µs (sync) and 297 µs (async) per write. That run held the same 1,024 count results while the same inserts went to an uncached sibling collection, so the owner routed each event without recording a write. That existing per-event work alone exceeded the threshold, so the original measurement could not separate the cost of the policy from the existing cost of the owner. On 2026-12-09, the maintainer replaced the criterion with the cost that the policy adds and kept the threshold:

> 4. **Retained results (amended).** With one `count_documents` result retained in each of the 1,024 selective groups and inserts into unrelated partitions, the owner CPU per write with the insert policy exceeds that of a matched run without a policy by at most 200 µs, or 1% of one CPU at 50 writes per second. The matched run retains the same 1,024 count results and sends the same inserts to an unconfigured, uncached sibling collection of the same database. Each run's owner CPU per write is measured against an equal window without writes, and the absolute owner CPU per write is reported.

Under the amended criterion, the validity check still added about 345 µs (sync) and 368 µs (async) per write. These figures combine the first implementation's runs with the matched baseline of the later campaign. A native microbenchmark of `record_write` with 1,024 retained rows confirmed that the per-write visit caused the cost. The implementation therefore [indexes published rows by selective group](../../../selective-invalidation.md#shared-owners), so a write visits only the rows that it withdraws. Every criterion below was measured again with that implementation.

## Production results

Measured on 2026-12-09 and 2026-12-10 with release wheels (`just build`) of `main` at [`b03c5052`](https://github.com/alessio-locatelli/client-query-cache/commit/b03c5052d2c1afa60c1d5a45f0720abf1a85515d) and of this change, using the hardware, software and MongoDB configuration of the [ceiling results](#ceiling-results), with `--diagnostics`. The SHA-256 digests of the extensions begin with `dd2c1f78` (`main`) and `b6e8e650` (this change). Every window completed 103 writes, except one window with 102 and one with 100, and no window recorded a bypass. Hits, latency, CPU and PSS are medians of three windows unless stated otherwise, and event bytes come from the separate instrumentation runs. Contrary to the conditions, only the cells of criteria 1–3 have instrumentation runs. The cells of criteria 4–6 without writes cannot have one, because they deliver no events. Their cells with writes deliver events that cells of criteria 1–3 already measured. Criteria 4 and 6 use the insert policy's inserts, which criterion 1 measured. Criterion 5 uses no policy, and this change does not modify the pipeline without a policy. No criterion uses event bytes outside criteria 1–3. Owner requests count worker requests and one-way admissions per window. A rerun made on battery power was discarded and repeated on mains power. Raw output remains untracked.

### Criterion 1: benefit

| Policy / reads             | API   | Hits none → policy | Median µs |      P99 µs | Total CPU s (policy share) | Owner requests |
| -------------------------- | ----- | -----------------: | --------: | ----------: | -------------------------: | -------------: |
| Insert / `find()`          | sync  |        0.4% → 100% |  690 → 63 | 1,006 → 187 |          2.78 → 0.58 (21%) |      8,158 → 0 |
| Insert / `find()`          | async |       24.4% → 100% |  786 → 64 | 1,163 → 189 |          3.08 → 0.68 (22%) |      6,322 → 0 |
| Insert / `count_documents` | sync  |        0.9% → 100% |  709 → 26 | 1,126 → 101 |          2.86 → 0.44 (15%) |      8,118 → 0 |
| Insert / `count_documents` | async |       18.3% → 100% |  825 → 28 | 1,207 → 100 |          3.27 → 0.51 (16%) |      6,812 → 0 |
| Counts / `count_documents` | sync  |        0.5% → 100% |  684 → 27 |   956 → 101 |          2.85 → 0.45 (16%) |      8,152 → 0 |
| Counts / `count_documents` | async |       21.3% → 100% |  806 → 28 | 1,187 → 103 |          3.16 → 0.53 (17%) |      6,590 → 0 |

Every targeted cell passes. With the policy, workers served every read from the shared index and sent no request to the owner. Owner CPU fell from 266–310 ms to 41–43 ms per window, and worker CPU fell from 1.39–2.16 s to 0.18–0.43 s. Owner PSS stayed at 41.2–41.5 MiB and combined worker PSS at 167.4–168.9 MiB.

The policies' projected hints enlarge the events that the owner's pipeline delivers, in logical BSON bytes per write:

| Writes                              | Policy | No policy | Policy | Growth |
| ----------------------------------- | ------ | --------: | -----: | -----: |
| Inserts into the read collection    | Insert |       329 |    364 |    +35 |
| Updates of the read collection      | Counts |       297 |    347 |    +50 |
| Inserts into the configured sibling | Insert |       333 |    368 |    +35 |
| Updates of the configured sibling   | Counts |       333 |    383 |    +50 |

Sizes without a policy differ between rows only through the written document's `_id` and the collection name. The updated documents of the read collection have integer `_id` values, while inserted documents and the sibling's documents have `ObjectId` values. An `ObjectId` lengthens the document key by 8 bytes and the resume token by 24 bytes, so the sibling's updates are 36 bytes larger than the read collection's, including the 4 bytes of its longer name. Each row compares the same writes, so the growth column does not depend on this difference.

### Criterion 2: ineligible reads

`find()` under updates, with the policies measured in sequence after the run without a policy:

| Policy | API   |  Hits | Total CPU s (change) | Owner CPU µs per write |
| ------ | ----- | ----: | -------------------: | ---------------------: |
| None   | sync  |  0.7% |                 2.72 |                  3,026 |
| Insert | sync  |  0.8% |         2.84 (+4.8%) |                  3,177 |
| Counts | sync  |  0.4% |         2.75 (+1.3%) |                  3,006 |
| None   | async | 25.1% |                 3.04 |                  2,788 |
| Insert | async | 21.6% |         3.21 (+5.6%) |                  2,968 |
| Counts | async | 24.5% |         3.04 (+0.1%) |                  2,825 |

Owner CPU per write divides all owner CPU, including about 6,300–8,200 worker requests per window, by the completed writes. The counts policy passes. The insert policy's async cell fails, as it did with the first implementation, which used 7.7% more total CPU. Its hits were also 3.5 points lower, and 5.4 points lower with the first implementation.

An update is not an insert, so under the insert policy it invalidates every group of the namespace and withdraws the same rows that the namespace withdrawal removes without a policy. The remaining differences are the proofs that workers compute and send after a local miss, and the owner's selective captures. Three measurements located the cost:

- **Admission.** A temporary instrumented owner counted outcomes in six async windows per variant. Per window, the policy runs had 3,012–3,341 misses carrying proofs against 3,046–3,286 plain misses, admitted 1,027–1,056 results against 1,016–1,057, declined 1,956–2,295 admissions as stale against 1,989–2,252, and served 159–209 owner hits against 157–177. Admission rejection, the generation fence and the group lifecycle therefore do not explain fewer hits.
- **Interleaved windows.** Twelve invocations alternated the variants as none, insert, insert, none, giving 18 windows of each. In the async cell, the insert policy's median total CPU was 3.10 s against 3.04 s (+2.0%; mean +2.7%), and its median hits were 23.7% against 24.8% (mean 23.5% against 24.9%). For the sync cell, it was 2.80 s against 2.79 s (+0.6%), with 0.6% hits for both variants. Owner CPU per window rose by 11 ms (async) and 8 ms (sync). In a permutation test across invocation medians, only the async owner CPU increase stands out from the variation between invocations (p = 0.013). Total CPU and hits do not (p = 0.31 and 0.27). The same test across individual windows, which overstates the independence of windows from one invocation, gives p = 0.015 for total CPU and p = 0.04 for hits.
- **Native work.** An owner capture with a partition took 0.63 µs, against 0.20 µs without one, and a worker's `read_proofs` took 1.06 µs. At about 3,200 proof-carrying misses per window, the native capture accounts for about 1.4 ms of the 11 ms owner increase. The remainder is the owner's Python handling and transport of the proof fields, about 3 µs per miss.

The policy's cost on ineligible reads is therefore an inherent per-miss cost: worker proofs and the owner's processing of them, about 1–3% of total CPU. The campaign's 5.6% and 7.7% exceeded every interleaved estimate, and both campaigns measured the runs without a policy first. Hits were lower with the policy in every measurement: by 3.5 and 5.4 points in the campaigns and by 1–1.5 points in the interleaved windows. The admission trace does not explain the interleaved reduction, and it is not distinguishable from variation between invocations, so it remains unexplained. Criterion 2 is not met: the cost needed the maintainer's approval, as the failure rules require.

### Criterion 3: unconfigured sibling

Reads of the unconfigured collection, with the policy's write kind sent to the configured sibling:

| Sibling writes | API   | Total CPU s none → policy | Interleaved, 18 windows each |
| -------------- | ----- | ------------------------: | ---------------------------: |
| Inserts        | sync  |      0.57 → 0.64 (+11.9%) |        0.610 → 0.617 (+1.1%) |
| Inserts        | async |       0.69 → 0.67 (−2.5%) |         0.697 → 0.697 (0.0%) |
| Updates        | sync  |       0.64 → 0.65 (+1.1%) |                            — |
| Updates        | async |       0.69 → 0.71 (+2.6%) |                            — |

Hits stayed at 100% and events grew by 35 bytes per insert and 50 bytes per update, so both policies pass. The campaign's +11.9% for sync inserts contradicted the −8.6% that the first implementation measured for the same cell. The read collection's path did not differ between the two implementations. The cell was therefore repeated with twelve interleaved invocations, as for criterion 2, and its windows did not separate. Owner CPU per window rose by 1.1 ms (sync, p = 0.019 across invocations), or about 11 µs per write for decoding the projected hints.

### Criterion 4: retained results

| Run                           | API   | Owner CPU µs per write | Increment |
| ----------------------------- | ----- | ---------------------: | --------: |
| Insert policy, group index    | sync  |                    276 |       +21 |
| Insert policy, group index    | async |                    271 |       −25 |
| Matched run without a policy  | sync  |                    255 |         — |
| Matched run without a policy  | async |                    297 |         — |
| Insert policy, validity check | sync  |                    600 |    ≈ +345 |
| Insert policy, validity check | async |                    665 |    ≈ +368 |

The group index passes the amended criterion: its increments are within the 20–40 µs by which the matched runs differ between APIs. It fails the original criterion. Because the matched run records no write, each increment also includes the bookkeeping that an owner without a policy does for a write to a cached collection, so the amended criterion overstates the policy's cost. Both runs served 100% hits. Owner PSS was 44.0–44.1 MiB with the policy and 43.3–43.5 MiB without it. The difference of 0.6 MiB covers the 1,024 groups with their guards and group index entries. Combined worker PSS was 172.1–173.6 MiB in both runs. In the native microbenchmark, `record_write` with 1,024 retained rows took 0.3 µs with the group index, against 40 µs with the validity check.

### Criterion 5: no regression without policies

Each cell ran both wheels in one invocation each, with the wheel order alternating between cells. Medians of three windows, `main` → this change:

| Reads / writes              | API   | Process-local median µs | Process-local CPU s | Shared median µs | Shared CPU s |
| --------------------------- | ----- | ----------------------: | ------------------: | ---------------: | -----------: |
| `find()` / none             | sync  |               190 → 188 |         0.99 → 0.98 |        186 → 182 |  1.00 → 0.97 |
| `find()` / none             | async |             61.5 → 70.0 |         0.48 → 0.59 |      74.0 → 62.8 |  0.62 → 0.54 |
| `find()` / updates          | sync  |               539 → 541 |         2.39 → 2.40 |        681 → 658 |  2.75 → 2.73 |
| `find()` / updates          | async |               634 → 651 |         3.14 → 3.19 |        776 → 771 |  3.10 → 3.05 |
| `count_documents` / none    | sync  |               101 → 125 |         0.57 → 0.64 |        109 → 115 |  0.65 → 0.66 |
| `count_documents` / none    | async |             29.0 → 24.2 |         0.41 → 0.29 |      39.4 → 31.8 |  0.53 → 0.45 |
| `count_documents` / updates | sync  |               585 → 553 |         2.55 → 2.48 |        712 → 696 |  2.87 → 2.84 |
| `count_documents` / updates | async |               684 → 681 |         3.33 → 3.31 |        830 → 829 |  3.33 → 3.30 |

In one cell, every repetition of this change was worse than every repetition of `main`: process-local async `find()` without writes, for total CPU. The first implementation's campaign flagged the same cell. Two further cells separated in favor of this change: shared sync `find()` without writes, and process-local sync `count_documents` under updates, both for total CPU. The flagged cell runs only process-local code without a policy, which this change does not modify, and native microbenchmarks of process-local hits measured about 2.1 µs (`lookup_namespace`) and 2.7 µs (`lookup_find`) with either wheel. Three interleaved runs repeated the cell with `--paths independent --models async`, alternating the wheels as A, B, B, A:

| Run                        | Invocations | Pooled median µs | Pooled total CPU s | Pairs separated | Permutation p, latency / CPU |
| -------------------------- | ----------: | ---------------: | -----------------: | --------------: | ---------------------------: |
| This change against `main` |          12 |      70.6 / 62.9 |      0.592 / 0.541 |          1 of 6 |                  0.07 / 0.05 |
| `main` against itself      |          12 |      64.7 / 64.9 |      0.553 / 0.575 |          1 of 6 |                  0.92 / 0.61 |
| This change against `main` |          24 |      74.1 / 70.5 |      0.604 / 0.587 |         1 of 12 |                  0.63 / 0.59 |

Each invocation has three windows. A pair is separated when every window of one invocation of the pair is worse than every window of the other, for either metric. The permutation test compares the invocation medians of the two wheels. The first run suggested a slowdown of about 12% at the edge of significance. The larger run, made on mains power, measured 5% higher latency and 3% more CPU. Those differences fall within the variation between invocations, which reaches 53–160 µs for one wheel. The equal separation frequencies are consistent with this result, but they are not the evidence for it. Criterion 5 passes: no slowdown reproduced. The runs cannot exclude a difference of a few percent in this cell.

### Criterion 6: shared advantage

| Path                 | API   | Hits | Median µs | P99 µs |      Total CPU s | PSS MiB owner + workers |
| -------------------- | ----- | ---: | --------: | -----: | ---------------: | ----------------------: |
| Process-local, 2 MiB | sync  |   0% |       581 |    957 | 2.56 (2.44–2.60) |                   178.1 |
| Shared, 8 MiB        | sync  | 100% |        73 |    231 | 0.64 (0.56–0.65) |            45.3 + 177.5 |
| Process-local, 2 MiB | async |   0% |       645 |  1,233 | 3.21 (3.20–3.24) |                   179.3 |
| Shared, 8 MiB        | async | 100% |        67 |    192 | 0.69 (0.68–0.70) |            45.1 + 179.0 |

The shared cache passes, at 21–25% of the process-local total CPU. The working set holds 4 MiB of documents, and every process-local manager reads through all of it. A 2 MiB manager therefore evicts each result before it reads that result again.

### Production decision

The counts policy meets every criterion and ships. The insert policy meets criteria 1, 3, 4 as amended, 5 and 6, but not criterion 2. On ineligible `find()` reads, it cost 1–3% of total CPU in the interleaved measurement and 5.6% in the campaign, against the 5% threshold, and it reduced interleaved hits by 1–1.5 points for a reason that remains unexplained. On 2026-12-10, the maintainer approved this cost and the remaining uncertainty about the hit reduction without further investigation: the measured benefits justify the overhead of an opt-in policy. Both policies ship.

### Reproduce

Build each wheel with `just build` in its checkout and copy it into the `dist/` directory of this checkout before each run, because the recipe installs the wheel from there. The common arguments are:

```bash
common=(--workloads hot --samples 1024 --hot-keys 32 --result-documents 8 --document-bytes 256 --read-rate 2000 --repetitions 3 --diagnostics)
writes=(--write-interval 0.02)
just benchmark-shared-cache -- "${common[@]}" "${writes[@]}" --method find --paths shared --write-operation insert --output /tmp/agents/c1-insert-find-none.json
just benchmark-shared-cache -- "${common[@]}" "${writes[@]}" --method find --paths shared --write-operation insert --selective insert --output /tmp/agents/c1-insert-find-policy.json
just benchmark-shared-cache -- "${common[@]}" "${writes[@]}" --method find --paths shared --write-operation insert --selective insert --repetitions 1 --event-bytes --output /tmp/agents/c1-insert-find-policy-events.json
```

For criterion 1, repeat the first two commands with `--method count_documents`, and for the counts policy, use `--method count_documents` and `--selective counts` without `--write-operation`. Repeat each cell of criteria 1–3 with `--repetitions 1 --event-bytes` for its event bytes; `--event-bytes` requires the write interval, and criteria 4–6 have no instrumentation runs. Criterion 2 runs `--method find` under updates without a policy, with `--selective insert` and with `--selective counts`. Criterion 3 adds `--write-collection unrelated` and, for the policy runs, `--policy-collection unrelated`. Criterion 5 runs `--paths independent shared` with `--method find` and `--method count_documents`, with and without the write interval, alternating the two wheels. Criterion 4 runs the policy and the matched run, each with and without writes; the runs without writes take neither `--write-operation` nor `--write-collection`:

```bash
c4=("${common[@]}" --hot-keys 1024 --method count_documents --paths shared)
just benchmark-shared-cache -- "${c4[@]}" "${writes[@]}" --write-operation insert --selective insert --output /tmp/agents/c4-writes.json
just benchmark-shared-cache -- "${c4[@]}" --selective insert --output /tmp/agents/c4-idle.json
just benchmark-shared-cache -- "${c4[@]}" "${writes[@]}" --write-operation insert --write-collection unrelated --output /tmp/agents/c4-base-writes.json
just benchmark-shared-cache -- "${c4[@]}" --output /tmp/agents/c4-base-idle.json
```

Criterion 6 runs:

```bash
just benchmark-shared-cache -- "${common[@]}" "${writes[@]}" --hot-keys 512 --document-bytes 1024 --method find --paths shared independent --write-operation insert --selective insert --shared-budget-bytes 8388608 --budget-bytes 2097152 --max-entry-bytes 1048576 --warmup single-pass --output /tmp/agents/c6.json
```

The interleaved runs invoke a single cell twelve or more times, alternating the variants as A, B, B, A, with `--models async` where only the asynchronous cell is compared.

The native microbenchmarks run from this checkout with `PYTHONPATH=. uv run python` and print microseconds per call. They reuse helpers from `tests/`:

```python
import time
import timeit

from client_query_cache import CacheConfig, SelectiveInvalidation
from client_query_cache._core.canonical import canonicalize
from client_query_cache._core.codec import encode_value
from client_query_cache._core.find_reads import PreparedFindRead, find_read_shape
from client_query_cache._core.keys import NamespaceId
from client_query_cache._core.selective_invalidation import (
    partition_scalar,
    read_proofs,
)
from client_query_cache._shared_index import LocalCacheCore, OwnerIndex, SharedOwnerCore
from tests.epoch_helpers import current_epoch
from tests.shared_cache.index_helpers import assign_slot, shape_key


def per_call(call, number=200_000):
    return min(timeit.repeat(call, number=number, repeat=7)) / number * 1e6


namespace = NamespaceId("db", "posts")
owner = OwnerIndex(4096, 64 << 20, 1, 4, 1, 60 * 10**9)
owner.set_progress(0, time.monotonic_ns())
shared = SharedOwnerCore(
    CacheConfig(max_namespaces=4), owner, ["db"], 4, 30.0, invalidation=True
)
assign_slot(shared, namespace)
epoch = current_epoch(shared, namespace)
for key in range(1024):
    capture = shared.capture_namespace_generation(
        namespace, partition=partition_scalar(key), expected_epoch=epoch
    )
    shared.admit_namespace_published(
        capture, ("count", key), encode_value(key), shape_key(("count", key))
    )
unrelated = partition_scalar(-1)
print(
    "record_write, 1,024 retained rows",
    per_call(lambda: shared.record_write(namespace, 0, partition=unrelated), 20_000),
)
assert owner.published() == 1024
shared.close()

local = LocalCacheCore(CacheConfig(), invalidation=True)
local.try_current_epoch(namespace)
partition = partition_scalar(17)
print(
    "capture without partition",
    per_call(lambda: local.capture_namespace_generation(namespace).release()),
)
print(
    "capture with partition",
    per_call(
        lambda: local.capture_namespace_generation(
            namespace, partition=partition
        ).release()
    ),
)
policy = SelectiveInvalidation(insert_partition_field="group")
print(
    "read_proofs",
    per_call(
        lambda: read_proofs(
            policy, None, {"group": 17}, collation=None, count=False, hinted=False
        )
    ),
)

plain = LocalCacheCore(CacheConfig())
plain.try_current_epoch(namespace)
for key in range(32):
    plain.admit_namespace(
        plain.capture_namespace_generation(namespace),
        ("find", key),
        [{"_id": key, "payload": "x" * 256}] * 8,
    )
print(
    "lookup_namespace hit",
    per_call(lambda: plain.lookup_namespace(namespace, ("find", 3))),
)


documents = [
    {"_id": key, "group": 3, "ordinal": key, "payload": "x" * 256} for key in range(8)
]
shape = find_read_shape(
    {"group": 3}, None, [("ordinal", 1)], 0, 0, collation=None, codec="codec"
)
prepared = PreparedFindRead(canonicalize(shape.family), 0)
plain.admit_namespace(
    plain.capture_namespace_generation(namespace),
    prepared.discriminator,
    documents,
    find_source=prepared.source,
)
print(
    "lookup_find hit", per_call(lambda: plain.lookup_find(namespace, prepared), 50_000)
)
```

The 40 µs for `record_write` came from the same benchmark against the replaced validity-check implementation, which this branch no longer contains. The admission counts came from a temporary harness run with a spawned owner that wrapped `SharedCacheOwner._handle_request` and `SharedCacheOwner._admit`. The wrappers counted `select-find` replies by whether the request carried proofs and counted the outcome of each `admit_namespace_published` call, and the owner wrote the counts to a file when it closed.
