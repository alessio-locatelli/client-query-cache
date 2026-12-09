# Proposal

## Why

The requirement "CI preserves reusable validation caches" demands that GitHub Actions persist every reusable cache a validation tool produces, but CI persists neither Cargo's build directory, its downloaded crates, nor cargo-deny's advisory database, and no document records why ([issue #376](https://github.com/alessio-locatelli/client-query-cache/issues/376)). None of these caches would make pull request runs faster, so the requirement, not the workflow, must change.

## What Changes

- Record the rejection of each Cargo cache in the contributor guide for CI validation caches.
- Require a cache only when its expected saving outweighs its costs, and a documented reason for each rejection.
- Leave the workflows unchanged.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `continuous-integration`: The validation-cache requirement.

## Impact

`docs/development/ci-validation-caches.md`.
