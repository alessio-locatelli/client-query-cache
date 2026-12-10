# Tasks

## 1. Shared proof extraction

- [x] 1.1 In `src/client_query_cache/_core/selective_invalidation.py`, extract `read_proofs` from `capture_read` as `design.md` D2 specifies and make `capture_read` call it. Add parametrized cases to `tests/core/test_selective_invalidation.py` showing that `read_proofs` returns the partition and dependencies that `capture_read` passes to the core for eligible, hinted, non-simple-collation and unsupported filters; verify with `just pytest -- tests/core/test_selective_invalidation.py tests/test_selective_reads.py`.

## 2. Server configuration

- [x] 2.1 Add the `invalidation` keyword to `SharedCacheServer` and the policy fields to `OwnerConfig` and `AttachmentConfig` (`design.md` D1, D3). Cover the "A shared server is configured" scenario of the `selective-invalidation` delta in `tests/shared_cache/test_public.py`: invalid entries and an unlisted database raise `CacheConfigurationError` without starting an owner, disabled-only policies normalize to none, caller mutation after construction has no effect, and the connection survives pickling with its policies.

## 3. Owner and native core

- [x] 3.1 Implement `design.md` D4 in `src/shared-index/src/local_cache.rs` and `local_cache/shared.rs`, and add the `invalidation` keyword to `SharedOwnerCore` in `src/client_query_cache/_shared_index.pyi`. In `tests/shared_cache/test_native_bindings.py`, drive a `SharedOwnerCore` with `record_write` and `record_index_change` and assert through the owner index which published rows remain: a partitioned row survives a different-partition insert and is withdrawn by a matching or unknown insert, an index change and a replacement; ordinary rows are withdrawn by every write; a core without `invalidation=True` keeps withdrawing every row. Verify with `just rust-tests` and `just pytest -- tests/shared_cache/test_native_bindings.py`.
- [x] 3.2 In `src/client_query_cache/_shared/coordinator.py`, construct the core with `invalidation=bool(policies)`, pass the policies to `ChangeStreamCoordinator`, and parse the optional proof fields of `select-namespace` and `select-find` (`design.md` D2). In `tests/shared_cache/test_owner.py`, assert that malformed proof fields detach the peer with `ProtocolError`, that well-formed fields reach `capture_namespace_generation` with the request epoch, and that the owner opens one stream per database with the projected pipeline only for configured databases.
- [x] 3.3 Replace the per-write validity visit of `design.md` D4 with the group index it now chooses, and cover membership consistency through admission, invalidation, replacement, eviction and group reclamation in `tests/shared_cache/test_native_bindings.py`.

## 4. Worker adapters

- [x] 4.1 In `src/client_query_cache/_shared/adapters.py`, resolve each shared collection view's policy once at construction and add `read_proofs` fields to the remote `select-find` and `select-namespace` requests of sync and async `find()` and `count_documents()` only, after a local-index miss. Add `tests/shared_cache/test_selective_reads.py` covering every scenario of the "Shared policies apply across attached workers" requirement with sync and async readers in separate processes and an external writer, counting MongoDB read commands to prove hits, including a hinted count and a cursor closed before complete consumption. Verify with `just pytest -- tests/shared_cache`.

## 5. Documentation

- [x] 5.1 Document the "Opt-in guidance explains cost and consistency" requirement in `docs/user/reference/shared-cache.md`, `docs/user/operations/shared-cache.md`, `docs/user/reference/api.md#selective-invalidation`, `docs/user/usage/selective-invalidation.md`, `context7.json` and the unreleased `CHANGELOG.md` section; update the ownership notes in `docs/development/selective-invalidation.md` and `docs/development/shared-cache.md`. Verify with `just lint` and `just docs-build`.

## 6. Performance validation

- [x] 6.1 Extend `development/benchmarks/public_shared_cache.py` for the [production acceptance conditions](../../../../docs/development/reports/shared-worker-cache/selective-invalidation/results.md#production-acceptance): let `--selective` apply to the shared path; add `--policy-collection {items,unrelated}` so a policy can target the written sibling; schedule writes at `start + n * --write-interval`, skipping no write; add `--shared-budget-bytes` and `--shared-arena-bytes` in place of the hard-coded 64 MiB and 80 MiB; add `--warmup single-pass`, which reads each hot key once without `_warm_complete`, keeping the full-residency check as the default; add `--event-bytes`, which opens a harness-side database stream with `build_change_stream_pipeline` and the window's policies before the writer starts, drains it after the writer stops and records the logical BSON bytes of its events; it is valid only for instrumentation runs. Extend `tests/benchmark/test_public_loop.py` for the new argument validation. Verify with a `--samples 64` smoke run of each new option.
- [x] 6.2 Measure every criterion in the report's production acceptance section with release wheels (`just build`) of this branch and `main`, running `--diagnostics` for owner request counts, and repeat each cell once with `--event-bytes` as its separate instrumentation run. Record the results, the decision for each policy and the reproduction commands in that report, replacing the ceiling's decision paragraph with the production outcome. Stop for the maintainer as the section's failure rules require. Criteria 4–6 have no instrumentation runs; the report's production results give the reason.
- [x] 6.3 Compare `just pytest -- tests/shared_cache tests/core -n 0` elapsed time for the tests that exist on `main`, run from the `main` checkout against each branch's environment, separately from the new tests, and record the result in the commit body.

## Code Quality

- [x] 7.1 Scan the entire file for edited or added tests (including pre-existing tests within the file) and ensure that the "Writing tests" guidelines from `CONTRIBUTING.md` are applied, including test parametrization.
- [x] 7.2 If you are Claude Code, confirm that you added no new prose to the code (all "why" explanations must go in the specs and commit bodies). OpenAI Codex is exempt from this rule because it understands the difference between garbage and valuable code comments.

## Workflow follow-up

- When syncing the deltas, change the `selective-invalidation` Purpose in `openspec/specs/selective-invalidation/spec.md` to name shared as well as process-local cached reads.
