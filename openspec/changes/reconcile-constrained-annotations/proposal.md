# Proposal

## Why

The constrained-annotation policy has two drifting descriptions: the `type-annotations` spec requires shared aliases from the private `client_query_cache._types` module in all repository Python code, while `AGENTS.md` adds that `development/scripts/` must not import them, without saying how those scripts state constraints. Neither describes public examples, which the `usage-examples` spec forbids from importing private modules, yet four of them import the aliases. The tree follows neither description consistently ([#580](https://github.com/alessio-locatelli/client-query-cache/issues/580)). Public examples should comply before the `1.0.0` release publishes its compatibility policy.

## What Changes

- Scope the shared-alias requirements, for constraints and documents alike, by execution environment rather than directory, with distinct rules for code in the project environment, public examples, and scripts that run without the library.
- Align the public examples and the development scripts that run with the library installed with those rules.
- Make the `type-annotations` spec the only detailed description of the policy and reduce the `AGENTS.md` guideline to a pointer.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `type-annotations`: which code uses the shared aliases and what public examples and library-free scripts use instead.

## Impact

- `openspec/specs/type-annotations/spec.md`, `AGENTS.md`
- `docs/examples/`
- `development/scripts/pgo_training.py`, `development/scripts/render_latency_chart.py`, `pyproject.toml` (Ruff per-file ignores)
