@AGENTS.md

---

## Dependencies

Add dependencies with `uv add` instead of editing `pyproject.toml` or `uv.lock` by hand. Let uv choose the version bound; write a specifier only for a documented compatibility constraint, never an arbitrary one. When the package is already locked as a transitive dependency, add `--upgrade-package <package>` so that uv resolves the newest compatible release instead of keeping the locked version.

## Docstrings and code comments

Never write docstrings and code comments.

_Note that ignore comments that suppress false-positives (e.g., `# noqa`, `# type: ignore`, `# pragma`) are obviously out of scope of these guidelines._

## PR description and conversation

Each piece of information must exist in exactly one location. Do not restate commit-body rationale in the PR description, do not restate the PR/commits/issue in the chat reply, and do not paraphrase or shorten it as a "summary" elsewhere.
