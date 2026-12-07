# Spec Delta

## ADDED Requirements

### Requirement: Snapshots report occupied entry slots

Cache snapshots SHALL report `entry_count` as the number of records that occupy `max_entries` capacity, counting resident values and retained unique-key aliases alike, together with `used_bytes` as stored BSON bytes, the configured `budget_bytes`, and the configured `max_entries`. Alias reclamation SHALL NOT increment eviction counts. Inspection SHALL remain local and read-only without exposing keys or the split between values and aliases.

#### Scenario: An operator checks whether the record limit is reached

- **WHEN** a manager with `max_entries` configured is inspected
- **THEN** `entry_count` can be compared directly with `max_entries`

#### Scenario: A miss admits a value but declines its alias

- **WHEN** alias capacity or key size prevents alias publication
- **THEN** inspection counts the retained value and one matching retention decline, without changing bypass or oversized counts or reclassifying the original miss

### Requirement: Every bypass recording names a fixed safe reason

Every ordinary bypass recording SHALL increment the existing ordinary aggregate count and exactly one count from a fixed, publicly typed reason vocabulary.

#### Scenario: A caller inspects the reason vocabulary

- **WHEN** a caller inspects the public bypass reason type
- **THEN** it distinguishes session-bound reads, incompatible read profiles, unsupported options, unsafe filters, unsafe projections, unsafe pipelines, uncanonicalizable keys, missing collections, views, time-series collections, unavailable metadata, unavailable streams, and invalidated admissions

#### Scenario: A missing collection produces a bypass

- **WHEN** an otherwise eligible read targets a collection that does not exist
- **THEN** its ordinary bypass recording is classified as a missing collection rather than as an unhealthy stream or incompatible read profile

#### Scenario: A read has several bypass conditions

- **WHEN** a read is session-bound and also has unsupported options
- **THEN** its facade-level bypass recording has one session reason according to the documented precedence, rather than counting both conditions

#### Scenario: An admission loses continuity

- **WHEN** a previously eligible admission is declined because its availability generation changed while the database is currently available
- **THEN** the existing bypass recording is classified as an invalidated admission without claiming that the stream is currently unavailable

## MODIFIED Requirements

### Requirement: Cache health is inspectable

With telemetry enabled, the manager SHALL expose immutable capacity (including the configured `budget_bytes`), hit, miss, eviction, and bypass observations through publicly importable result types, without returning document values, queries, credentials, or resume tokens.

#### Scenario: An application inspects the manager

- **GIVEN** telemetry is enabled
- **WHEN** an application requests a cache inspection snapshot
- **THEN** it receives immutable capacity (including the configured `budget_bytes`), hit, miss, eviction, and bypass observations in publicly importable result types, without document values, queries, credentials, or resume tokens

### Requirement: Manager inspection is synchronous and read-only

With telemetry enabled, both execution models SHALL provide synchronous, local manager inspection that performs no database I/O, starts no stream, resets no counter, and changes no cache state.

#### Scenario: An asyncio application inspects statistics

- **GIVEN** telemetry is enabled
- **WHEN** an application requests a snapshot from an asyncio manager
- **THEN** it receives an immutable result synchronously without awaiting or performing database I/O

#### Scenario: Repeated inspection is read-only

- **GIVEN** telemetry is enabled
- **WHEN** an application inspects a manager repeatedly, including after close
- **THEN** inspection exposes the available statistics observations without reopening streams or resetting cumulative counters

### Requirement: Cache storage has a shared bounded budget

Each cache manager SHALL enforce one configurable weighted BSON memory budget, `CacheConfig.budget_bytes`, shared by its collections. It SHALL evict least-recently-used entries as needed and SHALL reject entries larger than its maximum entry size.

#### Scenario: A new value exceeds the budget

- **WHEN** a cache admission would exceed the configured `budget_bytes`
- **THEN** the manager evicts eligible least-recently-used values or declines an oversized value without exceeding the budget

### Requirement: Manager access preserves stream-cost inspection

Both manager execution models SHALL expose per-database stream-cost snapshots and discovery of the databases with stream-cost telemetry through synchronous, read-only manager accessors. A snapshot SHALL report the database name and cumulative stream polls, logical event bytes, and invalidations for that database's change stream.

#### Scenario: A caller reads stream measurements through a manager

- **WHEN** a caller requests stream-cost measurements or active measurement databases through the manager
- **THEN** the observations reflect the manager's change streams without additional database requests or state mutation

### Requirement: Process-local retention limits are optional

`CacheConfig` SHALL expose `max_entries` and `max_key_bytes`, each defaulting to `None` (disabled) and otherwise accepting only a positive exact built-in integer. Invalid input SHALL raise `CacheConfigurationError` naming the field. Limits SHALL apply independently across all collections of one process-local manager in both execution models.

#### Scenario: Existing admission defaults are preserved

- **WHEN** neither limit is configured
- **THEN** admission has no additional count or key-size restriction and performs no key-size accounting

#### Scenario: A limit is configured independently

- **WHEN** one limit is a positive built-in integer and the other is `None`
- **THEN** construction succeeds and only the configured restriction applies

#### Scenario: Invalid retention limit input

- **WHEN** either limit is zero, negative, a Boolean, an integer subclass, a float, a string or another non-null non-integer value
- **THEN** configuration construction raises `CacheConfigurationError` before storage initialization

### Requirement: Retained record capacity includes aliases

After each completed mutation, resident values plus retained unique-key aliases SHALL NOT exceed `max_entries` when configured. Replacement SHALL count only the surviving record. Value admission SHALL reclaim aliases before evicting least-recently-used values as needed. Alias publication at capacity SHALL be declined without displacing a resident value. Captures and registered namespace state SHALL NOT count as resident records.

#### Scenario: Small results exhaust record capacity before BSON capacity

- **WHEN** a new value would exceed the record limit while BSON space remains
- **THEN** aliases are reclaimed first and least-recently-used values are evicted only as needed to admit the value within both limits

#### Scenario: One identity has many aliases

- **WHEN** publishing an additional unique-key alias would exceed the record limit
- **THEN** that alias is not retained, the native result and any admitted identity value remain available, and one entry-capacity decline is recorded

#### Scenario: Replacement and concurrent mutation

- **WHEN** replacement, alias displacement and admission race
- **THEN** the completed mutations retain at most the configured number of records without deleting a newer replacement

### Requirement: Key-size declines preserve native delivery

A candidate whose key charge exceeds `max_key_bytes` SHALL NOT be retained. Equality SHALL be admitted if other checks pass. A sizing failure SHALL decline retention. These decisions SHALL preserve native results, errors and cursor delivery, leave existing valid entries intact, and record one key-size decline per declined value or alias publication.

#### Scenario: A large query returns a small result

- **WHEN** the encoded result fits the BSON limits but its key charge exceeds the configured key limit
- **THEN** the complete native result is delivered and the candidate is not retained

#### Scenario: Only a non-composite identity admission's alias is too large

- **WHEN** a non-composite identity admission's value fits its limits but its accompanying alias does not fit the key limit
- **THEN** the identity value can be admitted and only alias publication is declined

#### Scenario: A size boundary or sizing failure is reached

- **WHEN** the key charge equals the configured limit or sizing cannot complete
- **THEN** equality passes the key check, while failure declines retention without surfacing a sizing error to the read caller

### Requirement: Retention accounting follows current ownership

Eviction, alias removal, invalidation, replacement, namespace reclamation and close SHALL release the corresponding retention capacity. In-flight captures SHALL retain their existing generation and availability guards. Dropping an alias for capacity SHALL NOT invalidate its identity value. A closed manager SHALL report zero entries.

#### Scenario: A capture outlives its resident entry

- **WHEN** eviction removes the last resident value while an identity capture remains active
- **THEN** any still-retained alias consumes capacity, and a later capacity reclamation can remove that alias without reviving stale admission

#### Scenario: A write or namespace lifecycle event releases records

- **WHEN** the existing lifecycle rules reclaim values or aliases
- **THEN** released records cease consuming capacity and later admission can reuse it

### Requirement: Retention declines have separate recording semantics

Snapshots SHALL expose cumulative `key_size_declines` (key over `max_key_bytes` or unsizable) and `entry_capacity_declines` (no room under `max_entries`), without distinguishing the kind of record declined. Each declined candidate SHALL record once. Unused alternative representations, aliases skipped after an identity-key failure and reclaimed old records SHALL NOT count as declines. These events SHALL NOT increment bypass or oversized counters.

#### Scenario: A value fits but its alias does not

- **WHEN** admission retains a value and declines its alias due to key size or count capacity
- **THEN** exactly one matching decline is recorded and the read's hit/miss and bypass observations retain their existing meanings

#### Scenario: Existing telemetry is collected

- **WHEN** an OpenTelemetry collection follows a retention decline
- **THEN** ordinary bypass totals, bypass reason series and oversized totals remain unchanged by that decline
- **AND** the decline is available through snapshot inspection without adding query-derived labels or redefining existing instruments

### Requirement: Count-enabled unique-key admission prefers a useful pair

With `max_entries` enabled, unique-key admission SHALL prefer an identity value and its alias as one useful pair, without adding a namespace value. If the pair cannot fit, it SHALL attempt the original namespace result instead. Pair failure SHALL NOT strand a newly admitted identity value or alias. Alias publication SHALL require a valid resident identity value; later alias retention SHALL follow existing capture and invalidation rules.

#### Scenario: One record fits

- **WHEN** an empty cache has `max_entries=1` and all candidate keys and value payloads individually fit
- **THEN** only the namespace value is retained and repeated original queries can hit
- **AND** one entry-capacity decline is recorded for the impossible pair without sizing its keys

#### Scenario: Two records fit

- **WHEN** an empty cache has `max_entries=2` and the identity key, alias key and single value payload fit
- **THEN** the identity value and alias are retained, the namespace value is absent, and both original unique-key and matching identity queries can hit

#### Scenario: Three records fit

- **WHEN** an empty cache has `max_entries=3` and the pair fits
- **THEN** only the pair is retained for that query, leaving a slot for another record

#### Scenario: The BSON budget fits only one value payload

- **WHEN** count capacity permits the pair but storing two copies of the result would exceed the BSON budget
- **THEN** pair admission requires only the identity value's usual BSON charge and no redundant namespace payload

#### Scenario: The original query key is too large

- **WHEN** the pair fits but the unused namespace key would fail its key check
- **THEN** the pair is retained without sizing or recording a decline for that unused key

### Requirement: Pair fallback decline observations are deterministic

Count-enabled unique-key admission SHALL record one blocking pair decline plus any namespace-fallback decline. Structurally impossible pairs SHALL be rejected before key sizing; otherwise identity key checks SHALL precede dependent alias checks. Choosing the pair SHALL NOT count its omitted namespace value as a decline. Retries SHALL NOT duplicate observations or leave speculative residency changes.

#### Scenario: A pair fails but its fallback succeeds

- **WHEN** the alias is blocked by key size or count capacity and namespace fallback is admitted
- **THEN** one matching decline is recorded for the alias, with no decline for the uncommitted identity value or successful fallback

#### Scenario: Both useful representations fail

- **WHEN** the identity key fails, preventing an alias attempt, and the fallback namespace key also fails
- **THEN** two key-size declines are recorded, one for the identity key and one for the namespace key, and none for the alias

## REMOVED Requirements

### Requirement: Advanced cache inspection remains available

**Reason**: Applications inspect caching through the manager; the native cache core is an implementation component whose admission, invalidation, and lifecycle operations can break coherence if called directly.

**Migration**: Call `snapshot()`, `stream_health_snapshot()`, `stream_cost_snapshot()`, and `active_stream_cost_databases()` on the manager, and pass the manager to `register_cache_metrics`.

### Requirement: Retention inspection separates values and aliases

**Reason**: Aliases are a storage detail of unique-key admission that applications cannot act on; "Snapshots report occupied entry slots" replaces this requirement.

**Migration**: Compare `entry_count` with `max_entries` instead of adding `alias_count`.

### Requirement: Bypass recording has fixed safe reasons

**Reason**: Its unspecified reason counted only reasonless recordings by direct callers of the cache core, which is now private, and every internal caller names a reason; "Every bypass recording names a fixed safe reason" replaces this requirement.

**Migration**: None; supported reads never recorded the unspecified reason.
