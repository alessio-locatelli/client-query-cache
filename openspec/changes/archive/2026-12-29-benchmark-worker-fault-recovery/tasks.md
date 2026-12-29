# Tasks

## 1. Regression coverage

- [x] 1.1 Add a disposable three-member replica set and verify a real primary
      election.
- [x] 1.2 Add a test-only process-control harness using real direct and
      independently cached workers.
- [x] 1.3 Cover stepdown, TCP connection loss, independent stream-history loss
      and cache clearing, and worker kill/replacement with observable reads.
- [x] 1.4 Synchronize independent workers' TCP cuts with a checked-out stream
      poll connection and assert a failed poll before accepting recovery.
- [x] 1.5 Keep socket-closure waits outside synchronous command callbacks.
- [x] 1.6 Force the next-poll callback path in the existing real-worker test
      and verify its cut, failed poll, and recovery without coverage exclusions.

## 2. Code Quality

- [x] 2.1 Review each affected test file in full against the "Writing tests"
      guidelines in `CONTRIBUTING.md`, including parametrization.
- [x] 2.2 If using Claude Code, confirm that code contains no added explanatory
      prose. Codex is exempt.
