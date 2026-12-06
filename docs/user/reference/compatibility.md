# Versioning and compatibility

`client-query-cache` follows [Semantic Versioning 2.0.0](https://semver.org/spec/v2.0.0.html). Code that uses only the public API as documented keeps working when you upgrade within a major version, for example from `1.2.0` to `1.5.1`, as long as the newer release still supports your Python, PyMongo, and MongoDB versions. The exceptions are the cache eligibility, diagnostic-type, and support-window changes described below.

## Public API

The public API is every name listed in `__all__` of these four packages, together with its documented parameters, attributes, return contracts, and behavior:

| Package                           | Contents                                                                     |
| --------------------------------- | ---------------------------------------------------------------------------- |
| `client_query_cache`              | Synchronous and shared managers, configuration, errors, and diagnostic types |
| `client_query_cache.synchronous`  | Synchronous managers and their diagnostic types                              |
| `client_query_cache.asynchronous` | Asyncio managers and their diagnostic types                                  |
| `client_query_cache.otel`         | `register_cache_metrics`                                                     |

Run `python -c "import client_query_cache; print(client_query_cache.__all__)"` to list the names of a package.

The following documented contracts are also public:

- documented exception types, including when each is raised;
- enum member values, such as the bypass reasons;
- OpenTelemetry instrument names and attributes, listed in [Monitoring](../operations/monitoring.md#opentelemetry-metrics);
- the logger names in [Monitoring](../operations/monitoring.md#observability), such as `client_query_cache.synchronous.streams`, even where the module that logs is private.

Everything else is private, even when Python lets you import it, and any release may change or remove it:

- modules whose name, or the name of an enclosing package, starts with an underscore, such as `client_query_cache._types` or `client_query_cache._core.config`;
- names that a public package defines but does not list in `__all__`, such as the type aliases in `client_query_cache.otel`;
- names that start with an underscore.

## What each release may change

| Release         | May contain                                                                                                                                                                                                                                                       |
| --------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Major (`2.0.0`) | Incompatible changes, such as removing or renaming a public name, removing a parameter, or making an optional parameter required. The release notes describe the migration.                                                                                       |
| Minor (`1.1.0`) | Backward-compatible additions, such as a new optional keyword argument whose default keeps the current behavior. Also the [cache eligibility](#cache-eligibility), [diagnostic-type](#diagnostic-types), and [support-window](#supported-versions) changes below. |
| Patch (`1.0.1`) | Backward-compatible fixes only.                                                                                                                                                                                                                                   |

A fix that makes the library behave as documented is backward compatible, even when code relied on the undocumented behavior. Performance can change in any release.

## Cache eligibility

A minor release can let more kinds of requests use the cache. That changes cache admission, hit rates, database traffic, and diagnostic counter distributions. A request that starts using the cache follows the [consistency model](../usage/consistency.md) for cached reads: it can return a cached result until its invalidation arrives, and a hit skips server execution and the server errors that execution would raise. The release notes announce each such change.

Within a major version, a release never weakens the documented consistency model, lifecycle contracts, or error reporting. It also never caches a request whose [bypass](api.md#bypass-conditions) protects correctness, such as a read that uses a session, a non-primary read preference, or a read concern other than majority or the default.

## Diagnostic types

Snapshots, statistics, and bypass reasons are built by the library for you to read, for example `CacheSnapshot`, `SharedCacheStatistics`, and `BypassReason`. Within a major version, their existing fields and enum members keep their names and meaning. A minor release can add fields to these types and members to their enums:

- Read fields by name; do not rely on the number or order of fields, for example through `dataclasses.astuple()`.
- When you handle reasons or statuses exhaustively, for example in a `match` statement, add a fallback branch for members you do not know.
- Do not construct these types yourself, for example in test doubles; a minor release can add required fields.

## Supported versions

The [requirements](../getting-started/installation.md#requirements) list the supported Python, PyMongo, and MongoDB versions. A minor release can:

- drop a Python or MongoDB version after its published upstream end of life, or after PyMongo drops it;
- raise the minimum PyMongo version, as long as the new minimum supports every Python and MongoDB version that the release supports.

The release notes announce each change. Package metadata declares the Python and PyMongo requirements, so dependency resolvers can select compatible releases. Dropping a Python or MongoDB version that is still maintained upstream and still supported by PyMongo requires a major release.
