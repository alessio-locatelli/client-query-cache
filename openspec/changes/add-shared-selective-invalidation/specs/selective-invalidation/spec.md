# Spec Delta

## MODIFIED Requirements

### Requirement: Collection policies are immutable constructor configuration

Both process-local `CacheManager` constructors SHALL accept an optional `invalidation` mapping from `(database, collection)` names to immutable `SelectiveInvalidation` values. The public type SHALL expose `insert_partition_field=None` and `update_dependencies_for_counts=False`. Configuration SHALL be snapshotted and validated before stream activation, and SHALL apply identically through indexed access and `get_cached_collection()`.

#### Scenario: Policies operate independently and together

- **WHEN** a manager configures either option alone or both options for one collection
- **THEN** only the enabled retention proofs apply to that collection, including when another collection activated its database stream first
- **AND** another manager using the same client retains its own policy

#### Scenario: Caller mutates the original mapping

- **WHEN** the caller changes the supplied mapping after manager construction
- **THEN** the manager continues using its original configuration without changing an active stream

#### Scenario: Invalid configuration is supplied

- **WHEN** an entry has malformed namespace names, a non-policy value, a non-Boolean update flag, or a partition field that is not a nonempty top-level name without dots, a leading `$`, or NUL
- **THEN** construction raises `CacheConfigurationError` before opening streams

#### Scenario: Configuration is absent or disabled

- **WHEN** `invalidation` is omitted, empty, or contains only policies with both options disabled
- **THEN** the existing invalidation behavior and routing-only projection apply without selective query analysis or retained selective state

#### Scenario: A shared server is configured

- **WHEN** a `SharedCacheServer` receives the same `invalidation` argument
- **THEN** the same validation, snapshotting and disabled-policy handling apply before the owner starts
- **AND** construction raises `CacheConfigurationError` when a policy names a database outside the server's `databases`

### Requirement: Opt-in guidance explains cost and consistency

Public documentation SHALL describe configuration, supported queries, fallback, capacity behavior, independent options, and practical workload trade-offs. It SHALL link the existing eventual-consistency contract and explain that selective retention adds no read-after-write barrier. Shared policies SHALL be configured on `SharedCacheServer`; `SharedCacheManager` SHALL NOT expose this policy.

#### Scenario: A user chooses a policy

- **WHEN** the user reads the API and usage guides
- **THEN** sync and asyncio examples show an author feed and count, identify the additional stream cost, and explain when saved database reads can justify it
- **AND** ordinary reads and raw access remain available under their existing contracts

#### Scenario: A user configures a shared server

- **WHEN** the user reads the shared-cache API reference and deployment guide
- **THEN** they show where the server accepts policies, state that workers inherit them from the connection, and contrast the owner's one stream per database with one stream per process-local manager

## ADDED Requirements

### Requirement: Shared policies apply across attached workers

A shared owner SHALL apply its startup policies to `find()` and `count_documents()` results admitted by any attached sync or asyncio worker, with the proof eligibility, composition, fallback and metadata bounds of process-local policies. Owner restart SHALL keep the configured policies and discard all selective state.

#### Scenario: A write proved unrelated in another process

- **WHEN** one worker admits a partitioned feed or dependency-guarded count and an external process performs a write that a configured proof shows cannot affect it
- **THEN** other workers continue to serve the shared result without a MongoDB read

#### Scenario: A write can affect a shared result

- **WHEN** a processed write is a matching or unproved insert, a relevant or unproved update, a replacement, or a deletion for the result's proofs
- **THEN** no worker serves the previous shared result

#### Scenario: A write crosses a shared admission

- **WHEN** a write that a proof cannot excuse is processed after the owner selected a miss and before the worker's admission arrives
- **THEN** the result is not published, while a write the proof excuses does not reject it

#### Scenario: The owner restarts

- **WHEN** a configured server restarts
- **THEN** workers serve no previous selective result and new admissions follow the same policies
