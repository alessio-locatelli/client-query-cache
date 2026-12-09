# Design

## Context

The shared owner (`SharedCacheOwner`) drives a native `SharedOwnerCore`, which is a subclass of the process-local `LocalOwner` with shared residency. It already contains the selective registry, `Body::Selective` nodes, guard validation, selective find sources and the projected-pipeline routing in `route_change_event`, but `SharedOwner::new` leaves `selective_enabled` false and the owner passes no policies to its `ChangeStreamCoordinator`.

Shared namespace misses select through the owner: `select-namespace` (counts and other scalar reads) and `select-find` call `core.capture_namespace_generation(namespace)` and return a handle; the worker reads MongoDB and admits through the handle. That capture is the authoritative admission fence. Identity misses can instead admit through the native queue with a worker token that includes the namespace mutation counter in the shared index; namespace results never use that path.

On every processed write, `State::namespace_written` advances the namespace mutation counter and withdraws every published namespace row. Workers serve local hits from the shared index without checking the mutation counter, so withdrawal alone decides whether a published result survives a write.

Shared reads bypass caching for any non-simple explicit or default collation, so a shared read that reaches the owner always has simple effective collation.

## Goals / Non-Goals

**Goals:**

- One policy engine: the process-local proof extraction, native registry, guards and routing serve both managers.
- No added work on shared local hits, and no added work at all when no policy is configured.

**Non-Goals:**

- Selective retention for identity results, `find_one()`, `aggregate()`, `distinct()` or `estimated_document_count()`, which process-local policies also exclude.
- Per-worker or per-manager policies.
- Changing the identity admission queue's namespace-wide mutation fence.

## Decisions

### D1. The server accepts `invalidation`

`SharedCacheServer(mongodb_uri, databases, *, config=..., client_options=None, invalidation=None)` validates the mapping with `normalize_invalidation` and additionally rejects policies whose database is not in `databases`, because the owner never streams other databases and such a policy could never apply.

| Option                                 | Pros                                                                                                                                                                                      | Cons                                                                                                                      |
| -------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------- |
| Server keyword (chosen)                | Mirrors `CacheManager(client, invalidation=...)`, where policies sit beside `cache_config` rather than inside it; the server already owns `databases`, so it can reject unusable policies | Another constructor keyword                                                                                               |
| `SharedCacheConfig.invalidation` field | One object for all owner settings                                                                                                                                                         | `SharedCacheConfig` holds finite capacities and is frozen and hashable; a mapping field breaks hashing and mixes concerns |
| `SharedCacheManager` keyword           | Matches the process-local manager call site                                                                                                                                               | Workers could disagree about one namespace, and the owner, which routes events, would not know the policy                 |

No unknowns; no follow-up is needed.

### D2. Workers compute proofs; the owner enforces them

Split `capture_read` in `_core/selective_invalidation.py` into a pure `read_proofs(policy, default_collation, filter_document, *, collation, count, hinted) -> tuple[bytes | None, tuple[str, ...] | None]` and the existing capture call. Process-local reads keep calling `capture_read`. Shared adapters call `read_proofs` with the filter and collation they already hold and add optional `partition` (bytes) and `dependencies` (list of strings) fields to their `select-find` or `select-namespace` request. Count reads pass `count=True` and `hinted` as process-local counts do. The owner validates field types, raising `ProtocolError` otherwise, and calls `capture_namespace_generation(namespace, partition=..., dependencies=..., expected_epoch=epoch)` with the request's epoch. Native capture keeps its existing size and path bounds.

| Option                                              | Pros                                                                                               | Cons                                                                                                  |
| --------------------------------------------------- | -------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------- |
| Worker computes (chosen)                            | Reuses the exact process-local extraction on the original filter; the owner does no query analysis | Requests carry up to 81 partition bytes and 32 paths of 64 bytes on misses                            |
| Owner derives proofs from the decoded canonical key | No request fields                                                                                  | Needs a second extractor over canonical forms, duplicating BSON equality, `$and` and dependency rules |

Workers are already trusted to supply admitted values, so accepting their proofs adds no new trust. No unknowns; no follow-up is needed.

### D3. Policies reach workers through the connection

`OwnerConfig` and `AttachmentConfig` gain an `invalidation` field holding the normalized policies as a tuple of `((database, collection), SelectiveInvalidation)` pairs, because `DatabasePolicies` uses `MappingProxyType`, which cannot be pickled into the spawned owner or workers. The owner and each manager rebuild `DatabasePolicies` once at construction. Collection views resolve their policy once, as `CachedCollection` does.

| Option                    | Pros                                                                  | Cons                                                                                                 |
| ------------------------- | --------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------- |
| Connection field (chosen) | Available before the first read; restart reuses it; no message change | Pickled connection size grows with the policy count                                                  |
| `hello` reply             | The owner remains the only holder                                     | Workers attached during an outage have no policy until they reconnect; adds a wire field and parsing |

No unknowns; no follow-up is needed.

### D4. Writes withdraw only invalid published rows

`State::namespace_written` advances the mutation counter as before. When the selective registry holds no group for the namespace, including every core without policies, it withdraws every published row unconditionally, as it does today. Otherwise it withdraws only the namespace's published rows whose nodes fail `State::valid`. Callers already update the namespace token, the selective registry and index generation before calling it, so ordinary rows, index changes, unknown events and unrelated selective groups are classified exactly as for process-local lookups. `SharedOwner::new` gains a keyword-only `invalidation: bool` that sets `selective_enabled`, and `admit_namespace_published` releases its capture after admission, as `admit_identity_published` already does, so selective reservations end with the request rather than at garbage collection.

| Option                                     | Pros                                                               | Cons                                                                                                  |
| ------------------------------------------ | ------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------- |
| Filter published rows by validity (chosen) | Reuses guard validation; unconfigured namespaces keep today's path | Visits every retained row of a namespace with selective groups on every write                         |
| Index published rows by selective group    | Withdraws only affected groups                                     | A second ownership index that must track eviction, replacement and reclamation alongside the registry |

The ceiling measurements do not include this per-write visit, whose cost grows with the retained rows; the [production acceptance criteria](../../../docs/development/reports/shared-worker-cache/selective-invalidation/results.md#production-acceptance) bound it with one retained result in each of the 1,024 selective groups. If it fails them, indexing published rows by group becomes necessary.

### D5. No protocol version change

The new request fields are optional. An owner ignoring them caches conservatively, and an owner receiving none captures conservatively, so the change is not an incompatible IPC change under `docs/development/shared-cache.md#protocol-version`. Mixed-version groups remain unsupported, and connection pickles already differ between releases.

## Risks / Trade-offs

- [A configured database pays the projected-hint stream and routing costs for all its writes, including for unconfigured collections in it] → The pipeline already scopes projections to configured collections; the [production acceptance criteria](../../../docs/development/reports/shared-worker-cache/selective-invalidation/results.md#production-acceptance) bound the cost for an ineligible read and for an unconfigured sibling collection.
- [A misbehaving worker could send a wrong proof and keep a stale result] → The same worker can already admit wrong values; proofs do not widen the trusted boundary.
- [Owner-wide group capacity is shared by all workers] → Groups beyond 1,024 fall back to ordinary guards, as in process-local managers.
