## Project Description

See [README.md](README.md).

## Development Guidelines

### General

- Use the OpenSpec workflow for new features, architectural changes, breaking changes, substantial refactoring, or any work that introduces or modifies requirements, specifications, or design decisions. Skip it for changes that preserve existing requirements and architecture, such as adding tests, fixing regressions, or making localized CI/configuration fixes, regardless of whether the implementation is technically non-trivial.
- Follow the [development-environment configuration requirements](openspec/specs/development-environment/spec.md) when changing tool settings or command flags.
- **Review findings in an active change:** While a branch's OpenSpec change remains active, valid review findings belong to that change. Amend its existing delta specs, design, or tasks when needed; when existing requirements already cover the behavior, add only the necessary task, implementation, and regression test. A review round never by itself justifies a new change. Create a separate change only when the finding is outside the active change's declared scope or the user explicitly requests a split. Archive only after the whole branch has been cleanly reviewed.
- Leverage the [Generic Development Workflow](openspec/generic_development_workflow.md) when planning designs and tasks.
- Follow SOLID, DRY principles, and maintain high-quality scalable and extendable architecture.
- **Prevent performance regressions.** When a change can affect library runtime performance (hot paths, I/O, algorithms) or test execution time, compare the affected performance metrics against `main` under equivalent conditions; inspection suffices for documentation-only, configuration-only, and other changes that cannot affect either. Keep improvements of any size when repeated matched measurements establish a stable benefit beyond noise; do not impose a minimum percentage. Reject a proven improvement only for a discussed, documented material reason, such as correctness risk or an adverse resource trade-off. Investigate measurement noise and every reproducible slowdown, regardless of size. Correct regressions or document their resource trade-offs; material adverse costs require discussion and explicit user approval before acceptance. Record measurements for major changes in the commit body. Compare existing tests separately from newly added tests.
- **Avoid redundant type conversions.** Eliminate unnecessary conversions (`str()`, `float()`, `list()`, etc.) by reconsidering the surrounding implementation and internal interfaces, including both producers and consumers. Preserve conversions required for correctness, ownership, or external interface contracts.
- **Eliminate avoidable overhead.** Treat redundant I/O, repeated computations, and unnecessary resource initialization as performance bugs, regardless of measured cost or frequency. Eliminate repeated work both within and across calls by reusing results or resources when inputs and dependencies remain equivalent (e.g., configuration loading, file reads, parsing, cache-key construction, calculations, and reusable resources). Never dismiss or defer a performance fix because its benefit is small, difficult to measure, or low-priority. Choose reuse or caching strategies that preserve correctness and improve overall resource efficiency, and follow the library's documented consistency and invalidation guarantees. Leave an optimization unresolved only with a concrete justification of a correctness risk or a greater overall resource cost.
- Keep the usage documentation in `README.md` and `docs/`, and the usage rules in `context7.json`, in sync with the code's public interface. Update affected rules and public guides in the same change as implementation, including return contracts, eligibility, consistency, lifecycle, and deployment requirements. Review rule meaning against the code and canonical public guides; valid JSON alone does not establish alignment. Document examples, hints, gotchas, and common misuse patterns. OpenSpec files are internal specifications for development—they are not intended for end-user consumption.
- Avoid using `get()` on dictionaries. Instead, use `try`/`except KeyError` when a key may be absent.
- **Constrained annotations:** State sign, bounds, and lengths with the aliases in `client_query_cache._types`, or with inline `annotated_types` metadata when no alias fits, never in comments. Preserve prose that explains domain meaning, such as a sentinel, an index base, cache eligibility, or the conditions under which a collection is empty. Import the aliases at runtime, never under `TYPE_CHECKING`, so that public dataclass annotations resolve through `typing.get_type_hints`; `development/scripts/` runs without the project installed and must not import them. Every written `int` or `float` type whose values cannot be negative, including type arguments and `cast` targets, is `NonNegativeInt`, `NonNegativeFloat`, or a narrower alias such as `PositiveInt`, `PositiveFloat`, or a probability; keep a bare `int` or `float` where negative values are legitimate, including negative sentinels, hashes, sort directions, signed differences, clock offsets, clock-skewed lag, and random seeds. Do not add prose that merely restates the values a bare annotation admits. Annotation metadata is not validation: explicit runtime checks stay authoritative for caller input. When an annotation needs narrowing, tests prefer `assert isinstance(...)`; `cast(...)` is a runtime call, so use it only where it runs once or a few times per application lifetime, such as configuration loading or report assembly, and never on hot paths such as cached reads or benchmark measurement loops.
- An `except` clause names one exception type. List several types in one clause only when the guarded code demonstrably raises each of them and a test covers each; otherwise delete the type that is never raised. Coverage marks a multi-type clause as covered as soon as one type fires, so it cannot show that the others are dead.
- Never use `contextlib.suppress`: coverage cannot show that its exception is never raised. Use `try`/`except <Type>: pass` instead, so that an unreachable handler shows up as a missed line.
- Any upstream defect (in the MongoDB server, its documentation, specification, or the official Python library) must be documented in the `docs/` with a corresponding URL pointing to a tracking ticket (if none exists on the public issue tracker, ask the user to create one).
- Immediately add a ticket URL (create one if it doesn't exist) to the repository docs for any known production discrepancy, follow-up work, or "revisit this later" notes. Never leave this information silently buried in the documentation without an owner. Any intentionally temporary production compatibility shim or alias retained beyond the current PR must have an open GitHub issue documenting its removal conditions.
- Treat all warnings from local tools and CI as actionable, even when commands succeed. Investigate and resolve their root causes; never silently ignore or hide warnings. Narrowly scoped suppression requires a documented justification. Warnings introduced by the current changes must be resolved before completion; pre-existing warnings outside the task's scope must be tracked in a GitHub issue.
- **Production-only runtime:** The installed Python package and Rust extension must contain only code with a genuine production purpose. Do not retain implementations or bindings solely for testing, benchmarking, comparison, research, or profiling. Development tooling and compile-time-only tests are permitted outside runtime builds. Follow the `production-library-scope` specs.
- **Do not compromise production design for testing:** Do not add runtime hooks, inspection APIs, alternate implementations, or conditional behavior solely to facilitate tests. Refactoring for testability is acceptable when it also improves production design or maintainability.

### Benchmarks and stress tests

- **Right-size workloads.** Choose iterations, payload sizes, concurrency, and duration based on the behavior being tested. Start with the smallest representative workload and increase it only when necessary to exercise the target condition, reduce measurement noise, or establish reproducibility. Avoid arbitrary oversized workloads.
- **Stop when evidence is sufficient.** For benchmarks, use repeated measurements to establish a stable result or report inconclusive findings. For stress tests, verify that the targeted conditions are actually exercised and repeat runs as needed to establish reliability. Do not waste resources chasing precision that cannot affect the engineering decision.
- **Document meaningful limits.** For maintained benchmarks and stress tests, document the workload configuration and rationale for its size or duration, including observed variability where relevant. Reassess legacy workloads when modifying them, especially when their execution costs appear disproportionate to their value.

### Non-package artifacts and review evidence

For benchmarks, reports, research notes, experimental scripts, and similar artifacts:

- **Track a file** when it provides lasting value for future maintenance, engineering decisions, understanding non-obvious design constraints, diagnosing problems, or reproducing important behavior.
- **Use the PR description** for concise findings, decisions, or reproduction instructions that matter to reviewing the change but do not justify a tracked file. Summarize relevant information rather than copying temporary artifacts.
- **Do not add anything** to the repository or PR description when it provides neither lasting maintenance value nor meaningful review value. Keep disposable experiments and intermediate outputs local.
- This repository uses rebase merging. Do not rely on PR branch names or pre-merge commit SHAs remaining accessible after merge.

### Generated artifacts

- Do not commit raw benchmark results, regardless of size: they can be regenerated. Store only a concise prose summary in Markdown, including the commands needed to reproduce the measurements.
- Include a JSON file only when it is genuinely important for future developers (for example, a fixed reproduction configuration), and keep it under 200 lines. Do not minify or reformat large payloads to evade this limit.
- Keep reproducible raw benchmark and diagnostic outputs untracked.

### OpenSpec completion

- After an OpenSpec change is fully applied and has passed review, proactively run `openspec-sync-specs`, run `openspec-archive-change`, and commit every file that belongs to the completed change. Treat these as one continuous completion sequence and do not ask for confirmation between steps.
- The review may come from a subagent or an external Codex session. Any substantive edit made after that review requires another review.
- Stop the completion sequence only for a concrete blocker: incomplete artifacts or tasks, blocking review findings, failed validation, an unresolved delta-to-main-spec conflict, an existing archive target, unrelated working-tree changes that cannot be separated safely, or a commit failure that requires user judgment. Report the blocker instead of silently skipping or weakening a lifecycle step.

### Writing tests

- Use `@pytest.mark.parametrize` when the same test logic should be run against multiple input/output cases. Prefer it over duplicating nearly identical test functions.
- Setup, teardown, or cleanup logic should be placed outside the test function itself. For example, a fixture can yield an object and perform cleanup.
- Tests should not duplicate the same code (e.g., `try`/`finally` blocks or inner functions). Extract and reuse such logic instead.
- Do not write tests for impossible scenarios solely to achieve 100% code coverage. If code is unused in production, delete it immediately—do not mask it with mocking or patching in tests.
- Use Hypothesis for invariants and operation-ordering over a real input space. Generate incidental values with `faker`, including realistic single-instance data. When an exact value matters, give it a descriptive name, constant, fixture, or short explanatory comment unless the file's git history already explains the choice.
- Postpone adding defensive code inside `tests/` until a real failure occurs. Fixing a failed test is cheap; maintaining prematurely added pseudo-defensive code costs context and creates false claims about an interface.
- Never write tests merely to achieve 100% coverage by masking code that never runs in a real application. Either delete dead code, or add a `# pragma: lax no cover` for cases that are flaky across runs, or add `# pragma: no cover` with a concise rationale.
- Do not write tests for helper utilities located inside the `tests/` directory. These internal test utilities do not require their own test coverage. Delete lines that are not exercised by the full test suite. Cases that genuinely depend on CI or other environment properties may use a pragma comment with a clear rationale.

### Infrastructure and CI/CD

- Avoid reinventing existing tooling. Before adding custom infrastructure, CI logic, validators, or automation, check whether the repository's existing tools or a maintained official/established solution already provides the required behavior.
- Prefer existing project mechanisms and built-in or official integrations, such as GitHub Actions, pre-commit hooks, linters, and framework features, over custom scripts that duplicate them.
- Add custom tooling only when the existing alternatives cannot satisfy the requirement cleanly. Document the rationale for non-trivial custom tooling in the appropriate durable design or project documentation.
- Do not add a custom validator or test merely to re-check configuration or behavior already enforced by the underlying tool.

### Validation, linting, formatting, testing

```bash
just lint
just format
# All tests and coverage report.
just tests_and_coverage
# Custom flags or arguments.
just pytest <any_pytest_args>
```

For more details or a first time setup see [CONTRIBUTING.md](CONTRIBUTING.md).

### Writing Commit Messages

- Commit proactively during the work after completing each dedicated part of a larger task.
- The commit body should communicate the "why," not just the "what." Include the rationale behind the changes, non-trivial decisions, and any other information that may be useful for future developers.
- The repository uses "rebase and merge" as the only merge strategy for PRs, so maintain a clean and tidy Git history. When addressing valid review findings against changes introduced on the current branch, create fixup commits targeting the affected commits. Autosquash the fixups before requesting another review or reporting the work complete.

## User-facing prose (README, program output)

- Read the README, landing page, and each quick start in isolation as a PyMongo developer discovering the library. Lead with the workload, benefit, and first useful step. Introduce advanced options with a concrete use case and link to their guide. State prerequisites before the relevant step.
- User-facing prose (README.md, `--help` text, CLI docs) must describe _current_ behavior only, in short, high-level, user-friendly language.
- **No historical/postmortem framing.** Phrases like "the old default", "before this flag existed", "used to qualify for X" are meaningless to a reader who only has the current codebase — they imply a diff against a history the reader can't see and doesn't care about. Describe what the feature does today, full stop.
- Non-recoverable persistent failures (such as missing files, missing dependencies, permission or access errors, etc.) must not go unreported. At minimum, produce a visible error message so users can either take corrective action or report the issue.
- **Do not compete with official documentation:** Do not teach users how to install third-party tools, how to debug or configure their environment, etc. Use a short hint and a reference to the official resource.
- Follow the editing policy in the HTML comment at the top of the [changelog source](CHANGELOG.md?plain=1).
- Keep README differentiators easy to scan and support performance claims with benchmarks. Reserve internals for guides where they explain a decision, procedure, or limitation.
- Link to one canonical explanation. When changing terminology, search the repository for the term, variants, and related references. Review matches in context, preserving historical records and unrelated meanings. Use plain language or link unfamiliar terms to their definition at first use on each page.
- Before cutting text, identify the question it answers. Compare the finished and pre-cleanup versions for lost or buried information. Give capabilities, trade-offs, examples, and evidence the prominence their audience and purpose warrant. Link to moved material where readers need it.

## `context7.json`

Update existing Context7 rules when their instructions become inaccurate or incomplete, in the same change as the affected implementation and public guides. Add a new rule only when it prevents a realistic coding-agent mistake not adequately addressed by existing rules. Consolidate or remove overlapping rules rather than accumulating additions. Keep detailed behavior in canonical user documentation.

## References

- [MongoDB Specifications](./docs/specifications) repository (Git submodule).
