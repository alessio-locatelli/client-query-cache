# Cyclic garbage collection on cache hot paths

Large, nested cached `find()` results made cyclic collection a measurable bottleneck. On CPython 3.15.2, the collector used about 18% of the large-result window, and disabling automatic collection increased throughput by a paired median of 25.4%. Small hits and sustained churn showed no repeatable improvement. Leave GC policy to applications and keep native cycle traversal intact.

## Matched results

The CPython 3.15.2 screen used six adjacent pairs of 10-second windows per workload. Values are medians across windows in each arm, shown as default GC → disabled automatic GC. Throughput ranges give the minimum and maximum of the six paired throughput changes.

| Workload           |           Reads/s | Paired throughput change range |      p50 (µs) |      p95 (µs) |      p99 (µs) |     p99.9 (µs) |
| ------------------ | ----------------: | -----------------------------: | ------------: | ------------: | ------------: | -------------: |
| Small `find_one()` | 122,379 → 122,740 |               −34.1% to +21.1% |   6.29 → 6.19 | 13.29 → 13.12 | 19.32 → 20.43 |  37.83 → 34.68 |
| Large `find()`     |         514 → 581 |                +6.0% to +41.5% | 1,650 → 1,412 | 2,773 → 3,002 | 4,153 → 3,398 | 18,804 → 4,349 |
| Four threads       |   68,392 → 68,003 |                 −2.0% to +1.2% | 13.58 → 13.65 | 20.40 → 19.99 | 39.33 → 38.74 |  5,247 → 5,255 |
| Four asyncio tasks | 117,072 → 115,613 |               −23.6% to +27.3% |   7.32 → 7.38 | 11.85 → 11.68 | 17.55 → 16.44 |  40.03 → 40.03 |
| Churn              |     1,524 → 1,493 |                −21.9% to +7.5% |     349 → 358 |     956 → 974 | 1,045 → 1,037 |  1,853 → 1,831 |

Large-result p99.9 improved in all six pairs, by about 75%–82%. Default GC performed a median of 468 young, 43 middle, and 3.8 full collections per second. Callback intervals accounted for 17.3%–18.7% of wall time across individual windows and a median of 17.8% of client process CPU time. Young collections used about 11.3% of wall time and full collections used about 5.6%. The median window averaged 14.8 ms per full collection, consistent with the observed p99.9 stalls. All 91 warm windows used for performance comparisons completed without query or metadata commands. The other three warm cases recorded zero collections, and default GC spent 2.8 ms in six collections across 60 seconds of churn. Churn completed 5,654 update-and-refill batches across both policies.

| Workload           | Steady RSS (MiB) | Peak sampled RSS (MiB) | Final full GC (ms) | Objects reclaimed in final full GC |
| ------------------ | ---------------: | ---------------------: | -----------------: | ---------------------------------: |
| Small `find_one()` |    56.40 → 56.48 |          56.43 → 56.54 |        14.7 → 14.7 |                              6 → 9 |
| Large `find()`     |    56.55 → 56.58 |          56.67 → 56.62 |        13.1 → 13.5 |                              0 → 9 |
| Four threads       |    62.59 → 62.62 |          62.64 → 62.64 |        20.9 → 21.4 |                              6 → 9 |
| Four asyncio tasks |    62.95 → 62.94 |          63.02 → 62.98 |        14.8 → 15.7 |                              3 → 9 |
| Churn              |    52.42 → 52.38 |          52.52 → 52.49 |        17.9 → 18.3 |                              6 → 9 |

RSS rose by at most 0.4 MiB during any disabled window. The lifetime RSS high-water mark also differed by less than 0.3 MiB between the arm medians for each workload. A final full sweep reclaimed a median of nine objects per case with automatic GC disabled. Across all 30,272 automatic large-result collections, CPython reported zero reclaimed objects. In this workload, the measured cost was scanning and aging live objects.

## Version and instrumentation checks

| CPython and workload | Reads/s, default → disabled | Paired throughput change range | p50 / p95 / p99 / p99.9 (ms), default → disabled       | Default collections/s | Default GC wall time | Steady / peak sampled RSS (MiB), default → disabled |
| -------------------- | --------------------------: | -----------------------------: | ------------------------------------------------------ | --------------------: | -------------------: | --------------------------------------------------- |
| 3.14.3 large         |                   430 → 447 |               −29.1% to +73.4% | 2.40 / 4.16 / 7.96 / 9.54 → 2.30 / 3.33 / 4.09 / 4.81  |                   207 |                15.3% | 53.91 / 53.91 → 54.00 / 54.03                       |
| 3.14.3 churn         |               1,144 → 1,280 |               −23.7% to +43.1% | 0.51 / 1.00 / 1.13 / 1.99 → 0.42 / 1.00 / 1.08 / 1.90  |                     0 |                   0% | 48.69 / 48.73 → 48.69 / 48.72                       |
| 3.14.7 large         |                   416 → 571 |               +19.6% to +54.4% | 1.80 / 3.85 / 5.06 / 21.72 → 1.51 / 2.48 / 3.47 / 4.16 |                   416 |                16.8% | 53.70 / 53.79 → 53.75 / 53.78                       |

These cross-checks used four pairs of eight-second windows per row. Large-result p99.9 fell in all four pairs on each 3.14 patch. On 3.14.3, paired throughput varied widely, and churn throughput varied even with zero collections. These differences bound what this host can resolve from throughput alone.

Four additional eight-second pairs on 3.15.2 omitted GC callbacks and per-read timers. Disabling automatic GC still improved large-result throughput in each pair by 22.1%–55.9%, with a paired median of 22.6%. The gain persisted without per-collection instrumentation.

## What the cache allocates

The process-local Rust core retains encoded BSON. A cached `find()` decodes the BSON array into a fresh tree of dictionaries, lists, and field values before filling the cursor's deque. Small exact-ID hits decode one document. Resident BSON `bytes` are untracked, and this benchmark releases decoded results after each read. The msgspec study measures a long-lived container of instances. [msgspec benchmark](https://msgspec.dev/benchmarks/#garbage-collection), [cached cursor](../../../src/client_query_cache/synchronous/_cursors.py), [result decoding](../../../src/client_query_cache/_core/native.py), [native storage](../../../src/shared-index/src/local_cache.rs).

`LocalCacheCore.__traverse__` locks the native state and visits Python references. Identity owners and captures expose references to keys, aliases, namespaces, and owners. Tests cover cycles through custom keys and native owners. Skipping an exact `bytes` payload is different from skipping a `PyBytes` subclass or removing an owner traversal that exposes cycle edges. [Native owner and cycle tests](../../../tests/core/test_native_owner.py), [CPython traversal requirements](https://docs.python.org/3.15/c-api/gcsupport.html).

## Where collection time came from

In a separate three-second diagnostic on 3.15.2, a callback counted collections while the cache's `decode_value()` ran. All 1,696 automatic collections in the large-result window started inside that decoder. The decoder occupied about 79% of elapsed time in the diagnostic, including the collector’s roughly 18% share of the window. A second diagnostic with 4,096 small entries found 4,096 resident identity owners and 4,096 untracked `bytes` reachable directly from the core. That window performed zero automatic collections. The large-result core held one resident `bytes` object. This locates the large-result trigger in result materialization and puts the visit to that one resident payload in perspective.

## Application threshold experiment

On 3.15.2 the default young-generation threshold was 2,000. A 1,024-document result can create over 7,000 list and dictionary objects during decoding. Raising that threshold to 8,000 kept cyclic GC enabled and increased throughput by 23.8%–29.1% in four eight-second pairs (median 25.6%). Median p99.9 fell from 23.1 ms to 4.6 ms. No collections ran in the tuned windows. A threshold of 4,000 still produced roughly one collection per result and used 17.9% of wall time for GC. Its four eight-second pairs showed no repeatable throughput gain (−5.7% to +0.7%). A separate 45-second observation per policy checked for short-term RSS growth and outstanding cleanup.

| Policy                | Reads/s | p99.9 (ms) | Steady / peak sampled RSS (MiB) | RSS growth (MiB) | Final GC (ms / objects) |
| --------------------- | ------: | ---------: | ------------------------------: | ---------------: | ----------------------: |
| Default threshold     |     560 |      16.99 |                   56.73 / 56.73 |             0.16 |               12.35 / 0 |
| Young threshold 8,000 |     670 |       4.00 |                   56.57 / 56.62 |             0.21 |               13.12 / 6 |
| Automatic GC disabled |     665 |       4.27 |                   56.57 / 56.57 |             0.18 |               13.27 / 9 |

A higher threshold is worth testing in an application with the same large-result allocation pattern and measured GC pauses. It applies to every workload in the interpreter and can delay reclamation of cycles elsewhere in the application. Verify collection activity, long-run memory, and tail latency with the application's own live heap and traffic before adopting a value. These short-lived BSON results released their memory mostly through reference counting. The study gives no evidence of a memory saving from GC tuning.

## Recommendation

- **Reduce Python allocations.** The measured eager `dict` result requires fresh mutable documents and must honor PyMongo codec behavior. `LookupResult` and the cursor's list/deque transfers are small compared with the decoded tree and occur outside the calls that triggered collection. A different result representation would incur compatibility and testing costs. No cache-internal change has a demonstrated benefit here.
- **Reduce native traversal.** Exact byte payloads already have no GC-tracked object layout. A visitor optimization can remove a no-op reference visit, with type checks or a stronger payload invariant for subclasses. It cannot remove the interpreter's full sweep, and the large-result case incurred its GC cost with a single resident value. Owner and capture traversal remain necessary for supported cycles.
- **Avoid permanent untracking and new dependencies.** Internal containers such as lookup results can hold arbitrary decoded values through custom codecs. A cycle-safe untracking scheme would need ownership and mutation rules across the complete reference graph. The measurements do not justify that added complexity or replacing BSON decoding.

These are process-local, closed-loop workloads on one host. Results are consumed and released immediately. Timing a shared-cache owner, an application that retains results, or arbitrary mixed production traffic could change the old-generation heap and collection behavior.

## Workloads and measurement

The study uses Fedora 45 on a four-core AMD Ryzen 3 210, a single Linux release-mode wheel built from `e40a9f0b` without profile-guided optimization, PyMongo 4.19.0 with its BSON C extension, and a disposable MongoDB 9.0.8 single-node replica set. Client processes were pinned to one logical CPU on each of three cores. MongoDB shared the host. Timed windows use the process-local public API with telemetry off. Each measured warm window checks a client-scoped PyMongo command listener before and after timing and fails if it observes a query or metadata command. The listener excludes database-level change-stream commands. PyMongo dispatches listener callbacks when a command is sent or completed, so cache hits execute no callbacks. A one-byte admission limit made the verifier reject small, large, and asyncio warm windows when those reads fell back to MongoDB. The listener is limited to warm workloads. Separate telemetry-enabled windows validate warm hits, churn admissions and evictions, and delivered invalidations under both GC policies. [PyMongo command monitoring](https://pymongo.readthedocs.io/en/4.19.0/api/pymongo/monitoring.html).

- **Small `find_one()`** rotates through 4,096 warm `_id` filters for documents of about 200 BSON bytes.
- **Large `find().to_list()`** reads 1,024 nested documents per request, about 709 KiB encoded. Every field is decoded and each result is released after the call.
- **Threaded and asyncio `find_one()`** use the small workload with four callers sharing one manager. The asyncio callers run as tasks on one event loop and yield between batches of 32 hits. Individual hot hits can complete without yielding.
- **Churn** rotates 512 small keys through a 128-entry cache. Each batch of 32 measured reads follows an update of a cached item in a second namespace and a read that confirms change-stream delivery. Churn throughput includes the write and freshness wait. Its request percentiles cover the 32 admission reads in each batch.

Each window uses a fresh process. The runner sets the GC policy before creating the client, then exercises the workload for 0.5 seconds after initial population. Established connections and warm entries are present before timing. The paired order reverses each block. Throughput uses a wall clock around the complete window, and latencies use a per-call monotonic clock. Warm scalar reads sample one in 17 calls into preallocated numeric arrays. Since 17 and the batch size of 32 are coprime, samples rotate through all batch positions. Large and churn reads are timed individually. Resident set size (RSS) is sampled twice per second and again after the timed window. The second-half median represents steady-state RSS and the maximum sampled value is the window peak. The process high-water mark also covers startup. `gc.get_stats()` supplies generation counts, and callbacks measure elapsed and collector-thread CPU time. A full collection after the window measures outstanding cleanup while the client and cache are still alive. A full sweep in the default arm gives the comparison for that cleanup cost. The runner uses `perf_counter` directly. `timeit` disables automatic GC by default. [CPython `timeit` reference](https://docs.python.org/3.15/library/timeit.html).

The supported floor is standard CPython 3.14. Python 3.14.0–3.14.4 uses an incremental old-generation collector and ignores `threshold2`. Python 3.14.5 restored the three-generation collector. This study checks both behaviors and CPython 3.15 with the GIL. [Supported interpreters](../../user/getting-started/installation.md#requirements), [CPython 3.14 GC changes](https://docs.python.org/3.14/whatsnew/3.14.html#garbage-collection).

## Reproduce

Run from the repository root against a fresh disposable replica set, such as the [contributor Compose service](../../../development/docker-compose.yaml). The runner creates its own database, and the churn case writes to it. Keep other clients off this MongoDB instance while timing. Build one local release wheel and use it for both policies and all interpreters.

```bash
set -euo pipefail
mkdir -p /tmp/agents
run_dir=$(mktemp -d /tmp/agents/cache-hot-path-gc.XXXXXX)
uv run --locked --group build -- maturin build --release --locked \
  --compatibility linux --out "$run_dir"
wheels=("$run_dir"/client_query_cache-*.whl)
wheel=${wheels[0]}
uri='mongodb://127.0.0.1:27017/?replicaSet=rs0'
cpus=0,2,4  # Adjust to one logical CPU per physical core on your host.
bench_python() {
  uv run --no-project --isolated --python "$version" --with "$wheel" \
    --with 'pymongo==4.19.0' --with 'psutil==7.2.2' -- \
    taskset -c "$cpus" python "$@"
}
bench() {
  bench_python -m development.research.gc_hot_paths.run --uri "$uri" "$@"
}
compare() {
  local version=$1 pairs=$2 seconds=$3
  shift 3
  local -a order
  for workload in "$@"; do
    for mode in default disabled; do
      bench --case "$workload" --seconds 2 --validate --gc "$mode"
    done
  done
  for ((block = 0; block < pairs; block++)); do
    order=(default disabled)
    if ((block % 2)); then order=(disabled default); fi
    for workload in "$@"; do
      for mode in "${order[@]}"; do
        bench --case "$workload" --seconds "$seconds" --gc "$mode"
      done
    done
  done > "$run_dir/matched-$version.jsonl"
}
version=3.15.2
bench --case seed
compare 3.15.2 6 10 small large threads async churn
compare 3.14.3 4 8 large churn
compare 3.14.7 4 8 large
```

The runner prints one record per process. Group records by case and build adjacent default/disabled pairs. Compute each pair's throughput change as `(disabled / default - 1) × 100`. Take medians across windows for throughput, window percentiles, and RSS. For collection frequency, divide each generation count by its own window duration before aggregating. Keep JSONL output local.

For the observer control, run four additional large-result pairs on 3.15.2 with `--seconds 8 --unobserved` and the same alternating GC order. For threshold trials, set the threshold before constructing the client and keep `--gc default`. Run four eight-second pairs per comparison, reversing the order in every other pair. Run each sustained case once for 45 seconds.

```bash
version=3.15.2
tuned() {
  local threshold=$1 seconds=$2
  bench_python -c '
import gc
import sys
from development.research.gc_hot_paths.run import main
threshold = int(sys.argv.pop(1))
gc.set_threshold(threshold, *gc.get_threshold()[1:])
main()
' "$threshold" --uri "$uri" --case large --seconds "$seconds"
}
tuned 4000 8
tuned 8000 8
bench --case large --seconds 8 --unobserved --gc disabled
bench --case large --seconds 45
tuned 8000 45
bench --case large --seconds 45 --gc disabled
```

Run the separate decoder-attribution windows on 3.15.2. Inspect `decode_attribution` in each JSONL record for collection counts during decoding, elapsed decoder time, and the core's direct and tracked references. The final explicit full collection runs outside the decoder.

```bash
bench --case large --seconds 3 --attribute-decode
bench --case small --seconds 3 --attribute-decode
```
