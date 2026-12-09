# Design

## Context

Three jobs in `.github/workflows/test.yml` compile `src/shared-index`: **Rust static checks** (`just rust-lint`), **Rust tests and concurrency models** (`just rust-tests`), and **Linux ARM64 runtime and distribution** (`uv sync` and `cargo test`). The static-check job is on the critical path, because the Rust tests, package, integration, and ARM64 jobs wait for it; the Rust tests job occasionally finishes last, and the ARM64 job finishes minutes before its run ends. None of the three jobs runs on `main`, so a pull request can restore only caches that its own earlier runs saved ([GitHub cache scope](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching#restrictions-for-accessing-a-cache)). The repository's caches already exceed GitHub's 10 GB default limit.

The measurements, method, and hit-rate data are recorded once, in the "Cargo build state" section of `docs/development/ci-validation-caches.md`; this design states only the decisions they support.

## Goals / Non-Goals

**Goals:**

- Decide separately for the build directory, the downloaded crates, and the advisory database, using one bounded experiment.

**Non-Goals:**

- Seeding Rust caches from `main`. That is [issue #607](https://github.com/alessio-locatelli/client-query-cache/issues/607), and it is the main revisit condition below.
- Caching the release builds of `just verify-release`, which compile an extracted source distribution in a temporary directory.

## Decisions

### D1: Evaluate Swatinem/rust-cache rather than custom cache steps

[Swatinem/rust-cache](https://github.com/Swatinem/rust-cache) v2.9.3, configured with `workspaces: src/shared-index -> target`, was the build-directory and registry candidate.

- **Pros:** It keys entries on the job, the compiler version, Cargo environment variables, and the Cargo manifests and lockfile; it keeps only dependency artifacts and crate archives, drops stale ones before saving, and disables incremental compilation.
- **Cons:** It runs `cargo metadata` and toolchain queries in its restore step, which costs about a second even on a miss, and it does not cover `~/.cargo/advisory-dbs`.
- **Alternative, custom `actions/cache` steps:** They would need the same key logic and pruning to stay small and correct. A full `target/` cache would also store the workspace crate, which Cargo recompiles anyway because checkout gives every source file a new modification time.

Conclusion: rust-cache is the representative implementation of these two caches; the advisory database was measured with `actions/cache`, because no maintained action covers it. No further research is needed.

### D2: Reject a build-directory cache

On a hit, the cache cuts compilation by 6–8 s per job, but restoring takes 1–6 s, and a miss adds the restore attempt and a save. About half of the runs that compile native code are the first run of their pull request and must miss. The expected saving on the critical-path job is therefore close to zero, while each pull request would add about 110 MiB of entries that evict other caches.

- **Alternative, cache only the ARM64 job:** It has the cheapest misses and a small expected gain, but it is off the critical path, the gain is smaller than the job's run-to-run variation, and the entry still evicts others.
- **Alternative, save only from `main`:** It would turn most pull request runs into hits without per-pull-request entries, but no job compiles native code on `main` until issue #607 adds one.

Conclusion: do not add the cache; revisit it with issue #607.

### D3: Reject a downloaded-crate cache

Cargo downloads the 47 locked crates in under a second, while restoring the registry alone takes longer. Conclusion: do not add it; no unknowns remain.

### D4: Reject an advisory-database cache

cargo-deny clones the 13 MiB RustSec database in under a second. With a restored copy, `cargo deny check` still fetches the latest advisories, and the fetch takes as long as the clone; every saved entry would also be new, because the database changes daily. Conclusion: do not add it; no unknowns remain.

### D5: Amend the requirement instead of the workflow

The requirement keeps its key-compatibility and authoritative-result guarantees and conditions persistence on a measured net benefit (see the delta spec). The alternative, adding caches without a benefit, only to satisfy the old wording, would slow most runs and evict useful caches. No further research is needed.

## Risks / Trade-offs

- [The decision rests on run times measured on 2026-12-09] → The documentation names the conditions under which to measure again.
- [The hit rate counts every later run of a pull request as a potential hit] → Eviction lowers the real hit rate, which strengthens the rejection rather than weakening it.
