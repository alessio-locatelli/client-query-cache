# Design

## Context

Motivation: see `proposal.md` (Why). Requirements: see the delta spec. #580 lists each development script's execution environment; only `pgo_training.py` and `render_latency_chart.py` both run with the library installed and annotate non-negative numbers, all with bare `int` or `float`.

Examples run through `uv run` with PEP 723 inline metadata and the library installed, so `annotated-types`, a runtime dependency of the library, is always present.

## Goals / Non-Goals

**Goals:**

- One canonical statement of which code uses the shared aliases.

**Non-Goals:**

- Type-checking `development/scripts/` with mypy; `[tool.mypy] files` excludes it, and enabling it is unrelated to the policy.
- Auditing library annotations, tracked in [#584](https://github.com/alessio-locatelli/client-query-cache/issues/584).

## Decisions

No decision below has unknowns or needs research or a prototype.

### D1: Public examples prefer library types, then inline `annotated_types`

The user chose this order. Pydantic defines `NonNegativeInt` and `PositiveInt` as `int` with the same `annotated_types` bounds, so model validation does not change. Inline metadata is written at each use, and `annotated-types` is listed with the library's own floor because the example imports it directly; listing it installs nothing extra.

- Alternative: rely on `annotated-types` arriving transitively. Cons: the script metadata stops listing a direct import.
- Alternative: a local alias per example. Cons: redeclares a shared constraint in each file.
- Alternative: publish the aliases in a public module. Cons: adds public API that semantic versioning would freeze.

### D2: Library-capable scripts may import the private alias module

`render_latency_chart.py` gets the Ruff `import-private-name` per-file ignore that `pgo_training.py` already has. Re-declaring aliases locally would violate the single-source requirement.

## Risks / Trade-offs

- [A script's execution environment changes later] → The requirements follow the environment, so review applies the matching rule from then on.
