# Proposal

## Why

Coding agents hand-edit the Vulture whitelist, which can leave suppressions that no longer correspond to analyzer output. Contributors need a repeatable update workflow and a check that catches edits to the generated file.

## What Changes

See [the design](design.md) for the generation and validation decisions.

## Capabilities

### New Capabilities

### Modified Capabilities

- `development-environment`: Contributor workflow for maintaining the Vulture whitelist.
- `continuous-integration`: Pull request scope for checking the generated whitelist.

## Impact

- Contributor tooling in `.pre-commit-config.yaml`, `justfile`, and `development/scripts/`.
- Contributor instructions in `CONTRIBUTING.md`.
- The existing Prek job in `.github/workflows/test.yml`.
