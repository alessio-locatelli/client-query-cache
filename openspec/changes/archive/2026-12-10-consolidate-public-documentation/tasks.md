# Tasks

## 1. Compatibility guidance

- [x] 1.1 Apply [the installation source decision](design.md#use-the-existing-installation-requirements-as-the-public-source). Search `README.md`, `context7.json`, and public guides for each minimum and its alternate spellings. Review remaining matches in context and verify readers at each entry point have the essential prerequisites and can find the local replica-set setup where relevant.
- [x] 1.2 Apply [the support evidence decision](design.md#use-support-evidence-at-the-installation-boundary). Review public claims covered by [the support limitation requirement](specs/public-library-documentation/spec.md#requirement-material-support-limitations-have-a-documented-reason) and verify each reason or link against its source.

## 2. Selective invalidation and rendering

- [x] 2.1 Apply [the API reference and usage guide decision](design.md#keep-the-api-contract-in-the-reference-and-the-worked-example-in-the-guide). Review the README and public guides for repeated explanations using [the canonical-source requirement](specs/public-library-documentation/spec.md#requirement-published-guides-preserve-canonical-sources-and-working-links). Compare the selective-invalidation pages before and after the edit to verify that readers can still find the full API contract, worked outcomes, and workload guidance.
- [x] 2.2 Apply [the parameter markup decision](design.md#put-the-union-type-in-ordinary-markdown-prose). Verify the [literal-pipe scenario](specs/public-library-documentation/spec.md#scenario-an-api-type-contains-a-literal-pipe), retained headings, and Markdown export using GitHub's Markdown preview and `just docs-build`.
- [x] 2.3 Update [Writing guidelines](../../../../CONTRIBUTING.md#writing-guidelines) with practical editing guidance for the [documentation delta](specs/public-library-documentation/spec.md). Verify that the guidance covers the canonical sources, when to explain support limits, and how to preview the verified rendering workaround.

## 3. Edition integration

- [x] 3.1 Preview the committed snapshots with `just docs-build-editions <release-tag> [<corrections-ref>]`. Verify the [README installation paths](specs/public-library-documentation/spec.md#scenario-the-released-package-and-main-have-different-requirements), edition-local links, and each corrected example against its edition's API. Use the same routes for the publication check in [the migration plan](design.md#migration-plan).

## 4. Code Quality

- [x] 4.1 If test files change, scan each complete file against the [Writing tests guidelines](../../../../CONTRIBUTING.md#writing-tests), including parametrization. Otherwise, verify that the diff contains no test-file edits.
- [x] 4.2 If Claude Code applies the change, review the diff for added prose in code and move rationale to the specs or commit body. Codex is exempt from this check.
