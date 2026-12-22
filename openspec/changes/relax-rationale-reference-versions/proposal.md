# Proposal

## Why

The requirement "Rationale references target the version in use" makes every automated version update stale the version-specific URLs in rationale comments until someone moves them by hand. Renovate and Dependabot change only the pinned version, so the references drifted: [issue #647](https://github.com/alessio-locatelli/client-query-cache/issues/647) lists prek, zizmor, and ast-grep references that cite older releases than the pins. Moving them on every update costs review effort without changing what a reader learns, because a claim checked against an earlier release stays evidence for that release.

## What Changes

- Replace the rationale reference requirement with one under which no version update requires moving a citation: documentation citations target stable documentation, and pinned citations record the release the claim was checked against. The delta spec holds the selection rules.
- Close [issue #647](https://github.com/alessio-locatelli/client-query-cache/issues/647) as not planned.

## Capabilities

### New Capabilities

### Modified Capabilities

- `development-environment`: rationale citation selection.

## Impact

`openspec/specs/development-environment/spec.md` only. Configuration, code, and existing rationale comments stay unchanged.
