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
