# Tasks

## 1. Decision record

- [x] 1.1 In `docs/development/ci-validation-caches.md`, replace the sentence that defers the Cargo decision to issue 376 with a link to a new "Cargo build state" section; add that section after "Rust toolchain downloads" with the measurement table, method, hit-rate data, rejections from `design.md` D2–D4, and revisit conditions linking issue #607. Update the table rows for Clippy, cargo-deny, and Cargo tests to link the section. Verify with `npm exec -- prettier --check docs/development/ci-validation-caches.md` and `uvx prek run lychee --files docs/development/ci-validation-caches.md`.
- [x] 1.2 Confirm that `.github/workflows/test.yml` and the justfile are unchanged by this change (`git diff --stat main -- .github justfile` prints nothing).

## 2. Code Quality

- [x] 2.1 Scan each entire edited or added test file, including its pre-existing tests, against the "Writing tests" guidelines in `CONTRIBUTING.md`, including parametrization; this change adds no tests, so confirm `git diff --stat main -- tests` prints nothing.
- [x] 2.2 If executing as Claude Code, confirm that no new prose was added to code.

## Workflow follow-up

- Sync the delta spec, archive the change, and commit after the branch passes review.
