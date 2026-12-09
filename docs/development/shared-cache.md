# Shared-cache implementation reference

Public configuration and operations belong in the [shared API reference](../user/reference/shared-cache.md) and [deployment guide](../user/operations/shared-cache.md). This page records details needed when changing the native implementation or investigating memory and publication costs.

## Ownership and validity

The parent starts a spawned owner with its own MongoDB client. Workers attach read-only native value mappings and bounded admission queues. The native `SharedOwnerCore` is authoritative for admission, eviction and invalidation and publishes admitted values to the shared index and payload arena; the Python owner process drives it from requests and change-stream events. Process-local `CacheManager` does not use this shared storage path.

Native readers check owner incarnation, namespace generation, database availability and upstream progress before serving a hit. Local misses capture validity tokens before reading MongoDB. The owner starts authoritative core capture before validating those tokens; reversing that order leaves a write race. Restart replaces mappings and workers discard cached attachment metadata. Preserve the lock-order and publication fences when changing this path.

The [delivery design](../../openspec/changes/archive/2026-10-15-ship-shared-worker-cache/design.md) and [miss-path design](../../openspec/changes/archive/2026-10-17-reduce-shared-cache-miss-cost/design.md) record the mechanisms and invariants. The [manager decision](decisions/keep-explicit-cache-managers.md) explains the public API boundary.

Shared adapters publish complete namespace results under their exact query discriminator, including scalar reads and unlimited cursors. Local hits reuse identity-reader validity checks; misses and compatible larger-limit find hits retain owner selection and authoritative capture. Publication uses the namespace's metadata epoch, while writes remove every published namespace result without removing unrelated identity results. This includes writes whose identity cannot be canonicalized. Published [selective results](selective-invalidation.md#shared-owners) are indexed by proof group, and a write removes only those of the groups it invalidates. Unique-key filters use namespace entries rather than identity aliases. The [sorted-find investigation](./reports/shared-worker-cache/sorted-find/results.md) records the predecessor workload; the [public contract](../user/reference/shared-cache.md#worker-managers-and-reads) defines supported reads.

## Protocol version

`PROTOCOL_VERSION` in `src/client_query_cache/_shared/wire.py` identifies the contract between an owner and its workers. Increment it with every incompatible change to the IPC messages, the cache-key encoding or the shared-memory contract. A shared-index layout change also increments `LAYOUT_VERSION` in `src/shared-index/src/index.rs`, which readers check when they map the index; the protocol increment makes the handshake reject the peer before that. Tests and fixtures that build frames use the constant, so an increment needs no fixture edits.

An owner answers a `hello` from another protocol version with an `error` reply stamped with the requester's `v` and `id`, whose `reason` names both versions. Workers raise `AttachmentConfigurationError` from it on initial attachment and on reconnection, so the error can surface during a read. Keep the `v`, `id` and `op` fields of `hello` and the `v`, `id`, `r` and `reason` fields of its error reply unchanged across versions: other releases rely on them to exchange this rejection. Any other frame with another version detaches the peer without a reply, including requests on an authenticated connection and native admission-queue frames.

Optional request fields that an owner can ignore without serving a wrong result, such as the selective proof fields, are not incompatible changes and need no increment. Versioning covers only the socket protocol. Mixed-version groups remain unsupported: processes can also fail earlier, for example when unpickling a `SharedCacheConnection` whose `AttachmentConfig` changed. Owners from 0.9.1 and earlier close the connection instead of replying, and workers treat that as an unavailable owner.

## Admission saturation

Workers without a data socket initially use the native admission queue. A full queue preserves the MongoDB result and drops the admission. A subsequent successful enqueue completes that recovery episode and permits disconnected identity misses to establish bounded socket fallback for 100 ms. Quiet enqueues do not extend the window. A drop advances the recovery generation, preventing a delayed success from completing a newer episode. Expiry returns disconnected readers to queue-only admission. Recovery retains the local capture until socket selection completes. If selection returns no reply, including connection refusal or retry cooldown, that same read can still admit through the native queue with its original validity token. Explicit owner bypasses remain authoritative. Existing connections keep their normal lease lifecycle and remain subject to the configured owner connection capacity. Existing capture, progress and invalidation fences still apply.

The [targeted saturation assessment](./reports/shared-worker-cache/admission-saturation/results.md) records the workload, losses, hit rates, CPU and latency tradeoffs. Full queues remain a best-effort admission boundary; cache capacity does not guarantee that every successful read is admitted.

## Native capacity limits

`SharedCacheConfig` validates native layout bounds before starting the owner:

- `arena_bytes <= ((1 << 32) - 1) * 8`, or 34,359,738,360 bytes, because arena word offsets use 32 bits.
- `namespaces <= (1 << 32) - 1`, or 4,294,967,295 slots.
- `slots` is a power of two no greater than `1 << ((sys.maxsize // 64).bit_length() - 1)`, so index sizing fits the native signed address space.
- `connections >= 2`, and `max_entry_bytes` must fit both `budget_bytes` and `arena_bytes`.

These are representational bounds, not recommended allocations or a claim that an allocation near them is feasible on a host. Public guides explain capacity pressure through hit rates and memory measurements rather than these layout numbers.

## Memory outside the accounted budget

The default 65,536-slot index occupies about 4 MiB in addition to the payload arena. Each attached worker maps shared pages and owns a bounded admission queue; Python/PyMongo objects, decoded documents and transient transport frames add private memory. Summing worker RSS double-counts shared pages: use group PSS or container memory alongside owner and worker measurements.

Shared find workers use the Rust key encoder to traverse each canonical query family once and build both the owner-selection key and exact local-lookup key. Specialized BSON scalars retain the Python wire codec. The family occupies one ordinary key-cache entry shared across limits, and each exact key occupies one further entry. Workers without a local index prepare only the owner-selection key.

Workers retain up to 8,192 key encodings. The owner retains up to 1,024 decoded read-shape keys and 256 encoded read-shape keys. These key caches retain only keys encoded in at most 4 KiB; canonical Python objects add overhead. Larger keys remain usable but are not retained in those encoding caches. Core state, publisher assignments and worker namespace hints are bounded by the configured `namespaces` capacity. A processed collection drop releases the owner's state and shared slot; reads for other names bypass shared caching while capacity is exhausted.

## Profile attribution for the public release workload

A separate one-repetition cProfile run for the [0.8.0 public measurements](../user/benchmarks/shared-cache.md) traced 8,000 shared hot reads per execution model. Instrumented time summed to 484 ms sync and 497 ms async. Cumulative times overlap and must not be added:

| Operation                                      | Sync cumulative ms | Async cumulative ms |
| ---------------------------------------------- | -----------------: | ------------------: |
| Identity normalization and key preparation     |              110.0 |               109.9 |
| Local index selection, payload copy and decode |               61.1 |                60.8 |
| Namespace getter, 32,000 calls                 |                3.8 |                 3.8 |

Identity preparation accounted for about 22–23% of profile time and local selection about 12–13%. No key encoding or namespace construction occurred during measured hot reads: key encodings are reused and collection views retain their namespace. Profiling overhead makes this run unsuitable for latency comparisons.

Use `--repetitions 1 --profile-dir /tmp/agents/shared-cache-profiles` with the public benchmark runner and a separate output file. Inspect `.pstats` files for one model, workload and path with Python's [pstats tooling](https://docs.python.org/3.14/library/profile.html#the-stats-class). Keep raw outputs untracked.
