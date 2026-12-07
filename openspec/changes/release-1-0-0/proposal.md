# Proposal

## Why

The library is feature-complete, has no known defects or planned breaking changes, and its open issues are low-priority, backward-compatible tasks. Staying on `0.x.y` signals API instability that no longer exists, reduces perceived maturity, and may discourage adoption. Releasing `1.0.0` requires first stating which names and behaviors the version number protects: today no public document defines the API boundary or what a breaking change is, the package advertises two undocumented internal classes in `__all__`, and four public examples import the private `client_query_cache._types` module, contrary to the `usage-examples` requirement that examples import nothing private.

## What Changes

- Define the public API boundary and the semantic-versioning compatibility policy for `1.x`, and publish it as a user guide.
- **BREAKING** (undocumented names only): stop exporting `ChangeStreamCoordinator` and `DatabaseStreamSupervisor` from `client_query_cache.synchronous` and `client_query_cache.asynchronous`; they remain internal to `._streams`.
- Remove private `client_query_cache._types` imports from the public examples.
- Declare `Development Status :: 5 - Production/Stable` in the package metadata.
- Point the Context7 import-path rule at the public boundary.
- Bump the package version to `1.0.0` and publish release notes that state the semantic-versioning commitment and the migration impact.

No features, behavior changes, or additional release-readiness gates are introduced; normal development continues under the published policy after the release.

## Capabilities

### New Capabilities

- `api-compatibility`: the public API boundary, what a `1.x` release may and may not change, and where users read that policy.

### Modified Capabilities

- `release-publishing`: package metadata declares the production-stable development status, and major-version release notes state the migration impact.
- `type-annotations`: public examples, which cannot import the private alias module, state numeric ranges with inline metadata.

## Impact

- `src/client_query_cache/synchronous/__init__.py`, `src/client_query_cache/asynchronous/__init__.py`
- `docs/examples/aiohttp_client_cache_example.py`, `cachier_example.py`, `cachier_async_example.py`, `fastapi_shared_example.py`
- New public guide under `docs/user/reference/`, `docs/zensical.toml` navigation, links from `docs/user/reference/api.md` and `docs/user/getting-started/installation.md`
- `context7.json`, `pyproject.toml`, `uv.lock` (project version), `CHANGELOG.md`
- `AGENTS.md` constrained-annotation guideline (examples exception)
