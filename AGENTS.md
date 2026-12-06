## Project Description

See [README.md](README.md).

## Development Guidelines

### General

- Use the OpenSpec workflow only for work that introduces or modifies requirements or design decisions, such as new features, architectural or breaking changes, and substantial refactoring. Never offer or create an OpenSpec change for work that preserves existing requirements and architecture, however technically involved: adding tests, fixing regressions, localized CI or configuration fixes, or routine hygiene such as consolidating a duplicated version pin or constant. Correcting a main specification that misdescribes unchanged intended behavior is such a fix; edit the specification directly.
- Follow the [development-environment configuration requirements](openspec/specs/development-environment/spec.md) when changing tool settings or command flags.
- Leverage the [Generic Development Workflow](openspec/generic_development_workflow.md) when planning designs and tasks.
- Follow SOLID and DRY principles.
- **Prevent performance regressions.** When a change can affect library runtime performance (hot paths, I/O, algorithms) or test execution time, compare the affected performance metrics against `main` under equivalent conditions; inspection suffices for documentation-only, configuration-only, and other changes that cannot affect either. Keep improvements of any size when repeated matched measurements establish a stable benefit beyond noise; do not impose a minimum percentage. Reject a proven improvement only for a discussed, documented material reason, such as correctness risk or an adverse resource trade-off. Investigate measurement noise and every reproducible slowdown, regardless of size. Correct regressions or document their resource trade-offs; material adverse costs require discussion and explicit user approval before acceptance. Record measurements for major changes in the commit body. Compare existing tests separately from newly added tests.
- **Eliminate avoidable overhead.** Treat redundant I/O, repeated computations, unnecessary resource initialization, and redundant type conversions (`str()`, `float()`, `list()`, etc.) as performance bugs, regardless of measured cost or frequency. Eliminate repeated work both within and across calls by reusing results or resources when inputs and dependencies remain equivalent (e.g., configuration loading, file reads, parsing, cache-key construction, calculations, and reusable resources). Remove a conversion by reconsidering the surrounding implementation and internal interfaces, including both producers and consumers; keep conversions required for correctness, ownership, or external interface contracts. Never dismiss or defer a performance fix because its benefit is small, difficult to measure, or low-priority. Choose reuse or caching strategies that preserve correctness and improve overall resource efficiency, and follow the library's documented consistency and invalidation guarantees. Leave an optimization unresolved only with a concrete justification of a correctness risk or a greater overall resource cost.
- Follow the [production-library-scope specification](openspec/specs/production-library-scope/spec.md). Beyond it, do not compromise production design for testing: add no conditional behavior or alternate code paths solely for tests, and refactor for testability only when that also improves production design or maintainability.
- Do not add public diagnostics, telemetry, or API surface without a concrete action that an operator or application takes from it.
- Update affected `README.md` and `docs/` guides and `context7.json` rules in the same change as the public interface or behavior they describe, as the [public-library-documentation specification](openspec/specs/public-library-documentation/spec.md) requires; valid JSON alone does not establish alignment. OpenSpec files are internal specifications, not end-user documentation.
- When writing or editing public guides, the README, `--help` text or other program output, the changelog, or `context7.json` rules, including documentation-only changes, follow the [writing guidelines](CONTRIBUTING.md#writing-guidelines) and the [changelog policy](CONTRIBUTING.md#changelog).
- Non-recoverable persistent failures (such as missing files, missing dependencies, permission or access errors, etc.) must not go unreported. At minimum, produce a visible error message so users can either take corrective action or report the issue.
- Avoid using `get()` on dictionaries. Instead, use `try`/`except KeyError` when a key may be absent.
- **Constrained annotations:** Follow the [type-annotations specification](openspec/specs/type-annotations/spec.md) for constraint annotations, shared aliases, and type narrowing.
- An `except` clause names one exception type. List several types in one clause only when the guarded code demonstrably raises each of them and a test covers each; otherwise delete the type that is never raised. Coverage marks a multi-type clause as covered as soon as one type fires, so it cannot show that the others are dead.
- Never use `contextlib.suppress`: coverage cannot show that its exception is never raised. Use `try`/`except <Type>: pass` instead, so that an unreachable handler shows up as a missed line.
- Before adding custom infrastructure, CI logic, validators, or automation, check whether the repository's existing tools or a maintained official or established integration, such as GitHub Actions, Prek hooks, linters, or framework features, already provides the behavior. Add custom tooling only when those cannot satisfy the requirement cleanly, document the rationale for non-trivial tooling in durable project documentation, and never add a validator or test that merely re-checks what the underlying tool already enforces.
- Before adding or changing benchmarks, stress tests, reports, research notes, or other artifacts outside the package, follow [Benchmarks and artifacts](CONTRIBUTING.md#benchmarks-and-artifacts).

### Defects, warnings, and follow-up work

- **Defects the current branch introduced**, including valid review findings against them, are fixed on that branch with fixup commits. While the branch's OpenSpec change remains active, they belong to that change: amend its delta specs, design, or tasks when needed; when existing requirements already cover the behavior, add only the necessary task, implementation, and regression test. A review round never by itself justifies a new change; create one only when a finding falls outside the active change's declared scope or the user explicitly requests a split. Archive only after the whole branch has been cleanly reviewed.
- **A pre-existing defect that blocks the current work** is a prerequisite, whether found while planning, implementing, or reviewing. Resolve it in its own PR before continuing, and link that PR or its issue from the blocked work. Whether the prerequisite PR needs its own OpenSpec change follows the applicability rule above; a separate PR does not by itself require a separate change.
- **Other pre-existing defects** are fixed in a dedicated commit when the fix is small and fits the current PR; otherwise, open a GitHub issue. Always open an issue for a flaky test, even when a rerun passes.
- Document every upstream defect (in the MongoDB server, its documentation, specification, or the official Python library) in `docs/` with a URL of its tracking ticket; if the public issue tracker has none, ask the user to create one.
- Give every known production discrepancy, follow-up, or "revisit this later" note an owner: add the URL of an open GitHub issue (create one if needed) to the repository docs instead of leaving it silently in prose. Any intentionally temporary production compatibility shim or alias retained beyond the current PR needs an open issue documenting its removal conditions.
- Treat all warnings from local tools and CI as actionable, even when commands succeed. Investigate and resolve their root causes; never silently ignore or hide warnings. Narrowly scoped suppression requires a documented justification. Warnings introduced by the current changes must be resolved before completion; pre-existing warnings outside the task's scope must be tracked in a GitHub issue.

### OpenSpec completion

- After an OpenSpec change is fully applied and the branch has passed review, proactively sync its delta specs, archive it, and commit every file that belongs to it, as one continuous sequence without asking for confirmation between steps, even when the review happened in a later session. The review may come from a subagent or an external Codex session; any substantive edit made after it requires another review.
- Stop the sequence only for a concrete blocker: incomplete artifacts or tasks, blocking review findings, failed validation, an unresolved delta-to-main-spec conflict, an existing archive target, unrelated working-tree changes that cannot be separated safely, or a commit failure that requires user judgment. Report the blocker instead of silently skipping or weakening a lifecycle step.

### Writing tests

Before writing or editing tests, follow [Writing tests](CONTRIBUTING.md#writing-tests).

### Validation, linting, formatting, testing

```bash
just lint
just format
# All tests and coverage report.
just tests_and_coverage
# Custom flags or arguments.
just pytest -- <any_pytest_args>
```

For more details or a first time setup see [CONTRIBUTING.md](CONTRIBUTING.md).

### Writing Commit Messages

- Commit proactively during the work after completing each dedicated part of a larger task.
- The commit body should communicate the "why," not just the "what." Include the rationale behind the changes, non-trivial decisions, and any other information that may be useful for future developers.
- The repository uses "rebase and merge" as the only merge strategy for PRs, so maintain a clean and tidy Git history and do not rely on PR branch names or pre-merge commit SHAs remaining accessible after merge. Target fixup commits at the branch commits they correct, and autosquash them before requesting another review or reporting the work complete; push the branch if it has an open PR.

## References

- [MongoDB Specifications](./docs/specifications) repository (Git submodule).
