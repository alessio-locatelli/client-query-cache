# Tasks

## 1. Policy

- [x] 1.1 Replace the "Constrained annotations" bullet in `AGENTS.md` with a single-line pointer to `openspec/specs/type-annotations/spec.md`; verify the bullet stays one unwrapped line and that every rule the old bullet stated is in the main spec or the delta spec.

## 2. Public examples

- [x] 2.1 In `docs/examples/fastapi_shared_example.py`, import `NonNegativeInt` and `PositiveInt` from `pydantic` instead of `client_query_cache._types`.
- [x] 2.2 In `docs/examples/aiohttp_client_cache_example.py`, `cachier_example.py`, and `cachier_async_example.py`, replace each `NonNegativeInt` with `Annotated[int, Ge(0)]` (`from typing import Annotated`, `from annotated_types import Ge`), remove the private import, and add `"annotated-types>=0.8.0"` to the PEP 723 `dependencies`; when the `dependencies` line would exceed Ruff's line length, use the multi-line form of `fastapi_catalogue_example.py`.
- [x] 2.3 In the other public examples, annotate every remaining non-negative number per "Shared aliases follow the execution environment": pydantic's `NonNegativeInt` in `fastapi_catalogue_example.py` and `fastapi_shared_example.py`, and `Annotated[int, Ge(0)]` or `Annotated[float, Ge(0)]` with `annotated-types` in the inline metadata in `aiohttp_client_cache_example.py`, `requests_cache_example.py`, and `py_abac_example.py`. Leave `argparse` `type=` converters and FastAPI `Query(ge=...)` parameters unchanged.
- [x] 2.4 Verify `git grep -n 'client_query_cache\._' -- docs/examples` returns nothing, `rg -n '\b(int|float)\b' docs/examples/*.py` lists only constrained, `type=`, or `Query` annotations, `just typecheck-examples` passes, and `just pytest tests/examples` passes.

## 3. Development scripts

- [x] 3.1 In `development/scripts/render_latency_chart.py`, import the shared aliases from `client_query_cache._types` and annotate every value that cannot be negative per "Numbers that cannot be negative state their range": measured durations and their `seconds` parameters as `PositiveFloat`, SVG coordinates and heights as `NonNegativeFloat`, font sizes as `PositiveInt`. Keep decades and unit exponents as bare `int`. Add `"development/scripts/render_latency_chart.py" = ["import-private-name"]` to `[tool.ruff.lint.per-file-ignores]` in `pyproject.toml`, beside the `pgo_training.py` entry and covered by a rationale comment in the existing style (`design.md` D2).
- [x] 3.2 In `development/scripts/pgo_training.py`, annotate every `int` or `float` whose values cannot be negative (byte targets, counts, limits, entry caps, budgets, durations, shares) with the narrowest fitting shared alias, including the `Workload` type alias; leave values that can be negative bare.
- [x] 3.3 Replace dictionary annotations of BSON documents and JSON objects in `pgo_training.py` and `render_latency_chart.py` with the shared `BsonDict` and `JsonDict` aliases per "BSON documents and JSON objects use object-valued aliases", including `pgo_training.py`'s local `Document` alias, its filter builder, and the chart's report parameter; narrow the report with structural pattern matching so that a malformed report still ends in the existing `SystemExit`.
- [x] 3.4 Verify `just lint` passes, `just pytest tests/test_pgo_training.py tests/benchmark/test_native_build_profile.py` passes, `uv run python development/scripts/render_latency_chart.py --help` exits 0, and `rg -n '\b(int|float)\b' development/scripts/render_latency_chart.py development/scripts/pgo_training.py` lists only signed values or `argparse` `type=` converters, and `uv run mypy --strict` passes on both scripts.

## 4. Code Quality

- [x] 4.1 Scan every test file this change edits in full, including pre-existing tests, and apply the "Writing tests" guidelines from `AGENTS.md`, including parametrization.
- [x] 4.2 Confirm that no new prose was added to code; all "why" explanations belong in the specs and commit bodies.
