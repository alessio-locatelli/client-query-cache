# Proposal

## Why

The requirement "CI preserves reusable validation caches" demands that GitHub Actions persist every reusable cache a validation tool produces, but the Rust jobs persist neither Cargo's build directory, its downloaded crates, nor cargo-deny's advisory database, and no document records why ([issue #376](https://github.com/alessio-locatelli/client-query-cache/issues/376)). A measured experiment shows that none of these caches has a net benefit under the current workflow, so the requirement, not the workflow, must change.

## What Changes

- Record measured rejections of a Cargo build-directory cache, a downloaded-crate cache, and an advisory-database cache, with their revisit conditions, in the contributor guide for CI validation caches.
- Amend the cache requirement so that CI persists a reusable cache only when a measured net benefit justifies it, and requires each rejection to be documented.
- Leave `.github/workflows/test.yml` unchanged.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `continuous-integration`: The validation-cache requirement conditions persistence on a measured net benefit.

## Impact

`docs/development/ci-validation-caches.md` and `openspec/specs/continuous-integration/spec.md`. The cache decision depends on [issue #607](https://github.com/alessio-locatelli/client-query-cache/issues/607), which would seed Rust caches from `main`; it does not block this change.
