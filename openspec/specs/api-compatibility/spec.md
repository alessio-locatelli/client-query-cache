# api-compatibility Specification

## Purpose

Defines which names and behaviors of the `client-query-cache` package form its public API and what each kind of semantic-versioning release may change, so that users can upgrade within a major version without code changes.

## Requirements

### Requirement: The public API boundary is explicit

The public API SHALL consist of the names listed in `__all__` of `client_query_cache`, `client_query_cache.synchronous`, `client_query_cache.asynchronous`, and `client_query_cache.otel`, with their documented parameters, attributes, return contracts, and behavior. Names absent from those lists and underscore-prefixed names SHALL be private, even when importable.

#### Scenario: A user imports a documented class

- **WHEN** a user imports a name that a public package exports and the public guides document
- **THEN** that name is covered by the compatibility policy

#### Scenario: A user imports from an implementation module

- **WHEN** a user imports a name from a module whose qualified name has an underscore-prefixed component, such as a public package's stream-supervision module
- **THEN** the compatibility policy does not cover that import, and any release may change or remove it

#### Scenario: A user imports an unlisted name from a public package

- **WHEN** a user imports a name that a public package does not list in its `__all__`, such as a type alias of the OpenTelemetry module
- **THEN** the compatibility policy does not cover that import

### Requirement: Private implementation has private names

Every module of the package other than the four public packages SHALL have at least one underscore-prefixed component in its qualified name, either its own name or the name of an enclosing package, such as `client_query_cache._types` or `client_query_cache._core.config`. Every module-level name that a public package defines itself without listing it in its `__all__` SHALL be underscore-prefixed.

#### Scenario: A user browses the package's modules

- **WHEN** a user or tool lists the modules of the installed package
- **THEN** every module whose qualified name has no underscore-prefixed component is one of the four public packages

#### Scenario: A user inspects an unlisted definition of a public package

- **WHEN** a user lists the names that a public package defines but omits from its `__all__`, such as the type aliases of the OpenTelemetry module
- **THEN** each of those names is underscore-prefixed

### Requirement: Documented observable contracts are public

Documented exception types, enum member values, OpenTelemetry instrument names and attributes, and logger names SHALL be part of the public API.

#### Scenario: A user alerts on a metric

- **WHEN** a dashboard or alert selects a documented OpenTelemetry instrument name and attribute
- **THEN** a minor or patch release keeps that name and attribute

### Requirement: Public packages export only documented names

Every name a public package exports SHALL be documented in the public guides. A public package SHALL NOT export an implementation type that the public guides do not document.

#### Scenario: A contributor audits a public package's exports

- **WHEN** a contributor compares a public package's exported names with the public guides
- **THEN** every exported name is documented there

### Requirement: Releases follow semantic versioning

The package version SHALL follow Semantic Versioning 2.0.0. An incompatible change to the public API SHALL require a new major version; backward-compatible additions SHALL require at least a new minor version; a patch release SHALL contain only backward-compatible fixes. Fixing behavior to match its documentation SHALL be backward compatible.

#### Scenario: A public name or parameter is removed

- **WHEN** a release removes or renames a public name, removes a parameter, or makes an optional parameter required
- **THEN** the release increments the major version and its notes describe the migration

#### Scenario: A public method gains an optional keyword

- **WHEN** a release adds an optional keyword argument with a default that preserves existing behavior
- **THEN** the release may be a minor release

#### Scenario: A user upgrades within a major version

- **WHEN** a user upgrades from one `1.x` release to a later `1.x` release
- **THEN** code that uses only the public API as documented runs without changes in an environment the later release still supports, except where it relies on what this policy lets a minor release change: cache eligibility and its effects, diagnostic-type additions, and support windows

### Requirement: Documented guarantees are not weakened within a major version

A minor or patch release SHALL NOT weaken the documented consistency model or lifecycle and error-reporting contracts, nor cache a request kind whose documented bypass protects correctness, such as session-bound reads or reads with a non-primary read preference or non-majority read concern. Cache eligibility, admission, hit rates, database traffic, and diagnostic counter distributions MAY change in a minor release; performance MAY change in any release.

#### Scenario: A minor release caches a previously bypassed read

- **WHEN** a minor release lets a request kind that previously ran through PyMongo use the cache
- **THEN** that request follows the documented consistency model for cached reads, including staleness until invalidation and hits that skip server execution and its errors, and the release notes announce the change

#### Scenario: A change would cache a session-bound read

- **WHEN** a change would serve a session-bound read from the cache
- **THEN** it is not released as a minor or patch version

#### Scenario: A change would weaken read consistency

- **WHEN** a change would let a cached read return results that the documented consistency guarantees exclude
- **THEN** it is not released as a minor or patch version

### Requirement: Library-produced diagnostic types may grow

Diagnostic snapshot, statistics, and reason types that the library constructs SHALL be stable for reading: existing fields and enum members keep their names and meaning within a major version. A minor release MAY add fields to these types and members to their enums. Constructing these types directly SHALL NOT be covered by the compatibility policy.

#### Scenario: A minor release adds a diagnostic field

- **WHEN** a minor release adds a field to `CacheSnapshot` or `SharedCacheStatistics`
- **THEN** code that reads existing fields keeps working, and code that constructs the type directly may need to change

#### Scenario: A minor release adds a bypass reason

- **WHEN** a minor release adds a member to a bypass-reason enum
- **THEN** existing members keep their values, and code that handles reasons exhaustively must tolerate unknown members

### Requirement: Support windows follow upstream end of life

A minor release MAY drop a Python or MongoDB server version after its published upstream end of life or after PyMongo drops it, and MAY raise the minimum PyMongo version when the new minimum supports every Python and MongoDB server version that release supports. Release notes SHALL announce each change, and package metadata SHALL declare the Python and PyMongo requirements so dependency resolvers can select compatible releases.

#### Scenario: A Python version reaches end of life

- **WHEN** a minor release drops a Python version that reached its upstream end of life
- **THEN** its release notes announce the drop and dependency resolvers on that Python version keep selecting the last supporting release

#### Scenario: A fix needs a newer PyMongo

- **WHEN** a minor release raises the minimum PyMongo version to one that supports all of the release's Python and MongoDB server versions
- **THEN** its release notes announce the new minimum and dependency resolvers select a compatible PyMongo

#### Scenario: A supported runtime is still maintained upstream

- **WHEN** a change would drop a Python or MongoDB server version that has not reached its published end of life and that PyMongo still supports
- **THEN** it requires a new major version

### Requirement: Users can read the compatibility policy

The public documentation SHALL publish the public API boundary, the semantic-versioning rules, and the support-window policy in one canonical guide, reachable from the reference navigation, the API reference, and the installation guide's dependency-upgrade guidance.

#### Scenario: A user plans an upgrade

- **WHEN** a user reads the installation guide's dependency-upgrade guidance
- **THEN** it links to the compatibility policy, which states what a major, minor, and patch release may change
