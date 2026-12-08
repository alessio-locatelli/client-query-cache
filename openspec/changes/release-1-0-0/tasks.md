# Tasks

## 1. Public API boundary

- [x] 1.1 Apply `design.md` D2 in `src/client_query_cache/synchronous/__init__.py` and `src/client_query_cache/asynchronous/__init__.py`; verify `uv run python -c 'import client_query_cache.synchronous as s, client_query_cache.asynchronous as a; assert not {"ChangeStreamCoordinator", "DatabaseStreamSupervisor"} & (set(dir(s)) | set(dir(a)))'` succeeds and `just lint` reports nothing new.
- [x] 1.2 Name `SharedBypassReasonCount` in the `SharedCacheStatistics` paragraph of `docs/user/operations/monitoring.md` in the same way as its `BypassReasonCount` counterpart and name the `reason` and `count` fields of both records (`design.md` Context); then confirm every other name in the four public `__all__` lists is still named in `docs/user/`, and verify the rendered page with `just docs-build`.

## 2. Public examples

- [ ] 2.1 Replace the `client_query_cache._types` imports in the four examples listed in `design.md` Context as described in `design.md` D6, adding `"annotated-types>=0.8.0"` (the floor in `pyproject.toml`) to the inline metadata of the three examples that import `annotated_types`; verify `git grep -n 'client_query_cache\._' -- docs/examples` returns nothing and `just typecheck-examples` passes.
- [ ] 2.2 Extend the "Constrained annotations" bullet in `AGENTS.md` with the public-examples exception from `specs/type-annotations/spec.md`; verify the bullet stays a single unwrapped line.

## 3. Compatibility policy documentation

- [x] 3.1 Write `docs/user/reference/compatibility.md` covering every requirement in `specs/api-compatibility/spec.md` for users: the four public import packages, private modules, what major, minor, and patch releases may change, diagnostic-type growth with guidance to tolerate unknown enum members, and support windows. Follow the `AGENTS.md` user-facing prose rules (current behavior only, no history). Verify every statement against the spec.
- [x] 3.2 Add `{ "Versioning and compatibility" = "reference/compatibility.md" }` as the last entry of the Reference group in `docs/zensical.toml`, and add the links listed in `design.md` Implementation notes to `docs/user/reference/api.md` and `docs/user/getting-started/installation.md`; verify `just docs-build` succeeds with strict link checking and the page appears under Reference.
- [x] 3.3 Update `context7.json` rule 1 per `design.md` Implementation notes; verify `python -m json.tool context7.json >/dev/null` and that the rule matches `docs/user/reference/compatibility.md`.

## 4. Release metadata and notes

- [x] 4.1 Set `pyproject.toml`'s version to `1.0.0`, insert `"Development Status :: 5 - Production/Stable"` as the first classifier, and run `uv lock`; verify `git diff uv.lock` changes only the `client-query-cache` version line, `just verify-release` passes, and `unzip -p dist/client_query_cache-1.0.0-*.whl '*.dist-info/METADATA' | rg -x 'Classifier: Development Status :: 5 - Production/Stable'` matches once.
- [x] 4.2 In `CHANGELOG.md`, rename "Unreleased" to `[1.0.0] - YYYY-MM-DD` (date per `design.md` Implementation notes), open a new empty "Unreleased" section above it, and write the section content from `design.md` Implementation notes, linking `docs/user/reference/compatibility.md`; verify it satisfies `specs/release-publishing/spec.md` "Major-version release notes state migration impact", the changelog editing policy, and that `uv run python development/scripts/extract_changelog_section.py 1.0.0` prints the section.

## 5. Code Quality

- [ ] 5.1 Scan every test file this change edits in full, including pre-existing tests, and apply the "Writing tests" guidelines from `AGENTS.md`, including parametrization.
- [ ] 5.2 Confirm that no new prose was added to code; all "why" explanations belong in the specs and commit bodies.

## Workflow follow-up

- After merge, the maintainer tags and publishes `v1.0.0` following `CONTRIBUTING.md` "Releasing", steps 4–6.
