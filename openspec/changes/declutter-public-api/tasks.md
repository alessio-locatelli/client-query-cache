# Tasks

## 1. Benchmark capture feasibility

- [x] 1.1 Prototype the harness capture from `design.md` D2 in `development/benchmarks/stream_cost/`: wrap the private invalidation path of one manager, record wall-clock and monotonic apply readings, and compare them with the current `invalidation_apply_readings` for one matched pair (`just pytest -- tests/benchmark/stream_cost -k pair_runner`). Record the outcome in `design.md` D2. If the fidelity is insufficient, stop and update the delta specs before continuing.

## 2. Public surface

- [x] 2.1 Apply the `design.md` D1 decisions to the four `__all__` lists, managers, shared managers, and diagnostic types, including the move from `release-1-0-0` described in D6. Verify that each list of public members equals the delta specs' documented sets with a `python -c` `dir()` check.
- [x] 2.2 Rename `CacheCoreConfig` to `CacheConfig` everywhere (`git grep -l CacheCoreConfig`), and reshape `register_cache_metrics` per `design.md` D4.
- [x] 2.3 Trace every `UnsupportedCacheRequestError` raise site to its supported-read callers per `design.md` D5. Make any escaping path record an `uncanonicalizable_key` bypass, adding a regression test for each.
- [x] 2.4 Delete the runtime features listed in `design.md` D2 and `BypassReason.UNSPECIFIED` from Python, the Rust extension, and `_shared_index.pyi`, replace the stream-cost reset with a private discard of lag samples used by stream recovery, apply D3 and D7, and remove orphaned helpers, stubs, and tests of removed mechanics.

## 3. Tests and benchmarks

- [x] 3.1 Adapt tests to retained observations and private production interfaces per `design.md` D2; test files may import private modules.
- [x] 3.2 Adapt benchmarks, research runners, and `development/scripts/pgo_training.py` per `design.md` D2, replacing each reset after warm-up (`development/benchmarks/stream_cost/multiprocess_run.py`, `shared_cache/worker.py`, `shared_cache/owner.py`, `development/research/native_local_integration/contention.py`) with a baseline snapshot that later snapshots subtract, and verify `just tests_and_coverage` and the stream-cost benchmark tests pass.

## 4. Documentation

- [x] 4.1 Update `README.md`, `docs/user/`, `docs/examples/`, and `context7.json` for every D1 decision. Move the slot-by-slot admission policy from "Optional retention limits" in `docs/user/reference/api.md` to `docs/development/architecture.md`, keeping in the API reference only what an application configures and observes. Verify `just docs-build` and `just examples`.
- [x] 4.2 Add each breaking change to the "Unreleased" section of `CHANGELOG.md`, following its editing policy, with the replacement or the reason none is needed.

## 5. Code Quality

- [x] 5.1 Scan every test file this change edits in full, including pre-existing tests, and apply the "Writing tests" guidelines from `CONTRIBUTING.md`, including parametrization.
- [x] 5.2 Confirm that no new prose was added to code; all "why" explanations belong in the specs and commit bodies.
