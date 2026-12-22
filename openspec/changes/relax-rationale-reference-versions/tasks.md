# Tasks

## 1. Superseded tracking

- [ ] 1.1 Close [issue #647](https://github.com/alessio-locatelli/client-query-cache/issues/647) as not planned with a comment that links this change's pull request and the requirement "Rationale references remain valid across version updates", under which its stale references are valid evidence. Verify that `gh issue view 647 --json state,stateReason` reports `CLOSED` and `NOT_PLANNED`.

## 2. Code Quality

- [ ] 2.1 Scan the entire file for edited or added tests (including pre-existing tests within the file) and ensure that the "Writing tests" guidelines from `CONTRIBUTING.md` are applied, including test parametrization.
- [ ] 2.2 If you are Claude Code, confirm that you added no new prose to the code (all "why" explanations must go in the specs and commit bodies).
