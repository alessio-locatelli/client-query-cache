# Tasks

## 1. Add the contributor commands

- [x] 1.1 Implement the helper and hook aliases from [D1 and D2](design.md#d1-reuse-the-pinned-vulture-hook-environment). Use a temporary Git checkout with a minimal `pyproject.toml` and Python sample to exercise a candidate, zero candidates, a syntax error alongside a candidate, and a missing output file. Check diagnostics and assert the file bytes after each run.
- [x] 1.2 Add the two `just` recipes and document their use and outcomes in `CONTRIBUTING.md`. Run both documented commands twice on the sample checkout with the repository's Prek pins and confirm that the ordinary all-files stage excludes the manual aliases.

## 2. Migrate the tracked whitelist

- [x] 2.1 Move the handwritten explanations to the source definitions and replace the direct-redirection hint with the contributor instructions. Inspect each newly emitted occurrence. Verify the regenerated file with `just check-vulture-whitelist` and the ordinary Vulture hook.

## 3. Verify the workflow

- [x] 3.1 Add the step and checkout setting from [D3](design.md#d3-check-whitelist-changes-against-the-merge-result). Verify the workflow with the existing GitHub Actions validator and confirm the step uses the checked-out tree and the event's base SHA.
- [x] 3.2 Exercise the step with a two-parent test merge from a shallow clone at depth two. Cover an unchanged whitelist with a source line move, a matching regeneration, a manual edit, a deletion or rename, and an invalid base ref. Confirm the hosted Prek job exercises the same gate when the implementation pull request is available.

## Code Quality

- [x] 4.1 If pytest files were changed, scan every test in those files against the `AGENTS.md` Writing Tests guidelines, including parametrization.
- [x] 4.2 If implementing with Claude Code, confirm that new code prose follows this project's OpenSpec authoring rule. Codex is exempt.
