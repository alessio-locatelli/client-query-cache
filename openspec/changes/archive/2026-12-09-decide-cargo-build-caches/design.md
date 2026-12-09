# Design

## Context

The "Cargo build state" section of `docs/development/ci-validation-caches.md` holds the measurements, method, hit rates, and reasons for each rejection; this design adds only the alternatives behind them.

## Goals / Non-Goals

**Goals:**

- Decide separately for the build directory, the downloaded crates, and the advisory database.

**Non-Goals:**

- Seeding Rust caches from `main`, which [issue #607](https://github.com/alessio-locatelli/client-query-cache/issues/607) tracks.
- Measuring every job that builds the native extension through `uv sync`.

## Decisions

### D1: Evaluate Swatinem/rust-cache rather than custom cache steps

- **Pros:** It already keys entries on the job, compiler, Cargo environment, manifests, and lockfile, and prunes everything except dependency artifacts and crate archives before saving.
- **Cons:** Its restore step runs `cargo metadata` even on a miss, and it does not cover `~/.cargo/advisory-dbs`, which was measured with `actions/cache`.
- **Alternative, custom `actions/cache` steps:** They would have to reimplement the same keys and pruning, or store the workspace crate, which Cargo recompiles anyway.

Conclusion: rust-cache represents both Cargo caches; no further research is needed.

### D2: Reject all three caches

- **Alternative, cache only the jobs with cheap misses, such as ARM64 and the other `uv sync` jobs:** The measured ARM64 gain is small and off the critical path, the other jobs were not measured, and each job would add an entry per pull request to a store that is already over its limit.
- **Alternative, save only from `main`:** Most pull request runs would hit without per-pull-request entries, but no job compiles native code on `main` until issue #607 adds one.

Conclusion: add no cache; issue #607 is the trigger for revisiting the build-directory cache.

### D3: Require a justified net benefit, not measurements

- **Alternative, require measurements for every rejection:** Obvious cases, such as a sub-second download, would need experiments that cannot change the outcome.
- **Alternative, add caches to satisfy the old wording:** They would slow about half of the runs and evict useful caches.

Conclusion: the requirement asks for an expected net benefit and a documented reason (see the delta spec); no further research is needed.

## Risks / Trade-offs

- [Timings drift as the crate and runners change] → The documentation names the conditions for measuring again.
