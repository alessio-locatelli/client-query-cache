# Design

## Context

Motivation: see `proposal.md` (Why). Requirements: see the delta specs.

Observed state on `main` at planning time (`8355a0d4`):

- `pyproject.toml` declares `version = "0.14.3"` and no `Development Status` classifier. The native crate `client-query-cache-shared-index` sets `publish = false` and ships only inside the wheel, so its version is not public.
- `client_query_cache.synchronous.__all__` and `client_query_cache.asynchronous.__all__` export `ChangeStreamCoordinator` and `DatabaseStreamSupervisor`, imported in each package `__init__` from `.streams`. No public guide documents them, and every repository consumer imports them from `.streams`.
- Of all other names in the four `__all__` lists, only `SharedBypassReasonCount` is never named in `docs/user/`: `docs/user/operations/monitoring.md` describes `SharedCacheStatistics.bypass_reasons` without naming its record type, while the process-local paragraph names `BypassReasonCount`. Neither paragraph names the records' `reason` and `count` fields.
- Four examples (`aiohttp_client_cache_example.py`, `cachier_example.py`, `cachier_async_example.py`, `fastapi_shared_example.py`) import `NonNegativeInt`/`PositiveInt` from `client_query_cache._types`; `fastapi_catalogue_example.py` already uses pydantic's equivalents.
- A search of tracked files (excluding archives, upstream specifications, research, and reports) for experimental, unstable, pre-1.0, `0.x`, alpha/beta, semver, stability, and maturity wording found no user-facing claim of experimental status, API instability, or a pre-1.0 compatibility policy. Past "Breaking changes" changelog headings are historical records.

## Goals / Non-Goals

**Goals:**

- Make the `1.0.0` promise precise enough that a user can tell whether an import or behavior is covered.

**Non-Goals:**

- Adding deprecation machinery or public API surface.
- README or landing-page repositioning; the version number, classifier, and release notes carry the stability signal.
- Automated enforcement of documented exports. A text-matching test would show only that a name is mentioned, not that its contract is documented, and documentation review already owns that responsibility.
- Changing how releases are tagged, verified, or published.

## Decisions

The user chose D1–D5. For every alternative below, nothing remains unknown, and no further research or prototype is needed.

### D1: Public boundary is `__all__` of four packages

Implementation modules and unlisted helpers carry underscore names (`synchronous._streams`, `._collection`, `._cursors`, `._database`, `._manager`, `._shared`, the asyncio counterparts, `client_query_cache._server`, and the internal names that `.otel` defines or imports), so the module layout shows the boundary without a reader consulting the compatibility guide. The user chose the renames after the `declutter-public-api` follow-up review, because they cost only churn before `1.0.0`, while IDE completion, documentation generators, and readers otherwise present these modules as public. Users configure logging by logger name, so every logger keeps its name (`client_query_cache.synchronous.streams`, `client_query_cache.shared`, and the like) instead of following the renamed modules.

- Alternative: `__all__` alone marks the boundary and modules keep their names. Pros: no renames. Cons: tools and readers see public-looking modules whose status only prose explains.
- `client_query_cache._server` holds the owner-side classes so that importing the package root does not load the worker adapters; `client_query_cache` re-exports its public names.

### D2: Remove the stream classes from the package namespaces

Delete both names from each `__all__` and delete the `from .streams import ...` line in each package `__init__`.

- Alternative A: keep and document them. Pros: no breaking change. Cons: freezes internal stream supervision under semantic versioning without a user need.
- Alternative B: drop them from `__all__` only. Pros: the package attribute keeps resolving. Cons: leaves an undocumented attribute on a public package that invites reliance despite D1.

### D3: Diagnostic types may grow in minor releases

- Alternative: stable constructors, so new fields need defaults. Pros: protects test doubles that build snapshots. Cons: every diagnostics addition needs a default even where none is sensible, as with `SharedCacheStatistics.oversized_bypasses`.

### D4: Support windows

Python and MongoDB server drops wait for published end of life or PyMongo's own drop. PyMongo publishes no per-line end of life, so its minimum may rise in any minor release whose new minimum still covers the release's supported runtimes. Pros: matches PyMongo's practice, and resolvers already honor `requires-python` and the PyMongo bound. Cons: a user on an end-of-life runtime stops receiving new minors.

- Alternative: any support change requires a major version. Pros: strictest promise. Cons: keeps end-of-life runtimes in CI or forces frequent majors, and can block fixes that need a newer driver.

### D5: Eligibility evolves, correctness contracts do not

Minor releases may cache more request kinds, which changes traffic, hit rates, staleness exposure, and which server errors a request surfaces. The documented consistency model and the correctness-protecting bypasses stay fixed.

- Alternative: any eligibility change is major. Pros: identical traffic and error behavior across `1.x`. Cons: blocks the library's main way of evolving.
- Performance is outside the guarantee because results depend on workload, hardware, and deployment.

### D6: Examples use library types or inline metadata

`fastapi_shared_example.py` switches to pydantic's `NonNegativeInt`/`PositiveInt`, as `fastapi_catalogue_example.py` already does. Pydantic defines both as `int` with `annotated_types` bounds, so model validation is unchanged. The aiohttp and cachier examples use `Annotated[int, Ge(0)]` and declare `annotated-types` in their inline metadata with the package's own `pyproject.toml` floor.

- Alternative: publish the aliases as a public module. Pros: examples keep the repository's alias names. Cons: adds public API that users do not need.
- Alternative: bare `int`. Cons: violates the range-annotation requirement.

### D7: Shared views are siblings of process-local views

`SharedCachedDatabase` and `SharedCachedCollection` stop subclassing `CachedDatabase` and `CachedCollection`. Private generic bases in each package's `_database`, `_collection`, and `_cursors` modules hold the navigation, PyMongo handles, request classification, and cursor lifecycle that both kinds share, and are parameterized by the manager and parent view types, so `[name]` lookups, attribute access, `database`, and `manager` report each family's own types. The process-local cache algorithms stay in the process-local classes, and shared `find_one` reuses the common request classification instead of the process-local implementation.

- Alternative: keep the subclassing and override `manager` with type-checker suppressions. Pros: `isinstance` against the process-local classes keeps matching shared views. Cons: the public types promise that a shared view's manager is a `CacheManager`, which it is not, so checked code such as `database.manager.stream_health_snapshot(...)` fails at runtime; freezing that under semantic versioning makes the defect permanent.

## Implementation notes

- Policy guide: `docs/user/reference/compatibility.md` ("Versioning and compatibility"), last in the Reference navigation. It is linked from the opening of `docs/user/reference/api.md`, from the "Dependency upgrades" section of `docs/user/getting-started/installation.md`, and, through a repository-relative path as in existing entries, from the changelog. The README and installation guide stay concise per their existing requirements.
- Context7: extend rule 1 rather than adding a rule, naming the four public packages and stating that other modules are internal. Agents copying the old examples would otherwise import `client_query_cache._types`.
- `1.0.0` changelog section: semantic versioning applies from this release, and `0.x` carried no compatibility guarantee. Code that does not import `ChangeStreamCoordinator` or `DatabaseStreamSupervisor` from `client_query_cache.synchronous` or `client_query_cache.asynchronous` needs no changes. "Breaking changes" lists that removal without a public replacement, because applications get stream supervision through the managers. The existing "Unreleased" performance entry moves into `1.0.0` unchanged.
- Version and date: the bump ships in this change so that the release notes land with the policy they cite. The changelog date is the day the release commit is prepared; if tagging happens on another day, the maintainer corrects it before the `CONTRIBUTING.md` per-release validation, which must test the tagged commit.

## Risks / Trade-offs

- [A user imports the stream classes from a public package] → The changelog names the removal; the classes were never documented.
- [A future export goes undocumented] → The "Public packages export only documented names" requirement makes review responsible for catching it.
- [Release date drifts from the changelog date] → Corrected before validation, as described in the version note above.

## Migration Plan

No user migration beyond D2. Before publication, roll back by reverting the change. After publication, PyPI versions are immutable, and a defect follows the "Failed releases" procedure in `CONTRIBUTING.md`.
