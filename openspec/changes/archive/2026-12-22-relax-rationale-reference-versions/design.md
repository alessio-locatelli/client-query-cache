# Design

## Context

Rationale comments cite two kinds of URLs. Documentation pages often have a stable alias, such as `https://doc.rust-lang.org/cargo/` or `https://docs.astral.sh/uv/`. Source citations point at lines, such as `https://github.com/taiki-e/cargo-llvm-cov/blob/v0.9.2/src/main.rs#L54`, and documentation that exists only as repository files has no stable alias; a default-branch URL can describe unreleased behavior. Renovate and Dependabot change pins without touching these URLs (see `proposal.md`, Why).

## Goals / Non-Goals

**Goals:** Make version updates need no citation edits, while every citation stays resolvable and supports its claim.

**Non-Goals:** Rewriting existing citations; see the requirement's "A version update leaves the rationale unchanged" scenario.

## Decisions

### D1: Stable documentation for published documentation, checked-release pins for everything else

Stable aliases rarely go stale for the defaults and options that rationales cite, and they need no edits on version updates. Source line anchors and repository-file documentation would point at moved lines or unreleased text on a default branch, so they keep a tag or commit of the release the claim was checked against; that release documents the evidence instead of claiming the current pin.

- **Pros:** No edits on version updates; readers of documentation citations see current documentation; source citations never break.
- **Cons:** A stable citation does not record the release against which its claim was checked. When the page later changes, the rationale can stop matching it without notice, and a renamed heading anchor lands at the top of the right page. The requirement's "Stable documentation describes another release" scenario pins such a citation once someone notices. Requiring a `verified against` phrase with every stable citation would keep the record at the cost of a version string in each such comment; the requirement "Rationale prose does not imply the version in use" already permits the phrase where an author finds it useful.
- **Unknowns:** None.

### D2: Alternatives rejected

- **Keep moving version-specific URLs on every update (the replaced requirement):** Exact, but every Renovate or Dependabot update needs a manual follow-up that rechecks unchanged claims, and the drift in [issue #647](https://github.com/alessio-locatelli/client-query-cache/issues/647) shows it does not happen.
- **Renovate regex managers that rewrite the URLs:** Renovate's custom managers can match versions inside URLs, but each tool would need its own pattern, and a rewritten line anchor or heading would cite a release nobody checked. Renovate also does not manage Dependabot-owned pins.
- **Version-pinned URLs as evidence for all citations, including published documentation:** Never break, but readers of documentation citations land on old editions. The maintainer preferred stable documentation where it exists.
- **Migrate existing citations now:** Rechecking every existing claim against stable documentation costs a large review for no behavior change, while the existing URLs remain correct evidence for the release they name.

None of these needs further research.

## Risks / Trade-offs

- [A stable documentation page changes a cited default after an upgrade] → The rationale then disagrees with its source until someone edits it. This risk exists for any citation once its tool updates; editing the setting or rationale triggers a recheck.
