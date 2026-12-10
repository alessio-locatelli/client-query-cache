# Design

## Context

See the [proposal](proposal.md#why) for the motivation. GitHub and PyPI display the same authored README, and the site renders separate development and release snapshots.

## Goals / Non-Goals

See the [documentation delta](specs/public-library-documentation/spec.md). Package metadata, executable version checks, dependency pins, and versions recorded for benchmark reproducibility retain their own purposes. The documentation edits preserve the existing support matrix, public APIs, and publication workflow.

## Decisions

### Use the existing installation requirements as the public source

Keep the compatibility matrix at `docs/user/getting-started/installation.md#requirements`. Keep the README quick start's existing default-edition link and add a distinct `/dev/getting-started/installation/#requirements` link for checkout installs from `main`. Retain the direct local setup link. Use relative requirements links on hosted pages and point the Context7 deployment rule to the requirements in its indexed source.

Generating a matrix from package metadata would reduce manual transcription of package constraints, but would require extra sources for runtime requirements and handling for GitHub and PyPI. One matrix in each source snapshot already accommodates release and development requirements.

### Keep the API contract in the reference and the worked example in the guide

Use `docs/user/reference/api.md#selective-invalidation` for option definitions, defaults, validation, eligibility, and fallback rules. Keep the existing guide's `#options` heading as the link to those definitions so old links keep working. Keep the author-feed configuration, concrete outcomes, and workload guidance in the usage guide. Review the guide's text below the options as well, including the duplicate index-hint and proof-capacity rules.

### Put the union type in ordinary Markdown prose

Use a parameter list with inline code outside the pipe table in the API reference. This keeps the actual Python type and default adjacent to the parameter without relying on table-cell escape handling. GitHub Flavored Markdown specifies escaped pipes inside inline code in a table, but the [development page](https://alessio-locatelli.github.io/client-query-cache/dev/reference/api/#selective-invalidation) displays the backslash. The [GitHub Flavored Markdown table example](https://github.github.com/gfm/#example-200) documents the GitHub behavior.

A plain-language type in the table would preserve the columns at the cost of the Python spelling, and a renderer override would couple the fix to site internals. Use the existing previews to verify the portable form.

### Use support evidence at the installation boundary

Explain the free-threaded exclusion in the requirements section using the package's published `abi3` wheels and the distinct free-threaded ABI. Keep the explanation limited to the package's current compatibility rather than claiming source builds are impossible or that future support has been rejected. [PyPI distribution files](https://pypi.org/project/client-query-cache/#files) · [PyO3 ABI documentation](https://pyo3.rs/v0.30.1/building-and-distribution#py_limited_apiabi3abi3t)

Link platform readers to the portability investigation for the native and libc boundaries and to the macOS and Windows issue for process-local work. The latter has a narrower scope than the general platform exclusion. [Portability investigation](https://github.com/alessio-locatelli/client-query-cache/issues/340) · [Process-local support issue](https://github.com/alessio-locatelli/client-query-cache/issues/357) · [Feasibility report](../../../../docs/development/reports/platform-portability/feasibility.md#shared-memory-portability-constraints)

## Risks / Trade-offs

Removing repeated guidance can hide an important reader action when a reference is too generic. Review the affected pages in isolation, including the local MongoDB setup, the worked selective-invalidation example, and the API's caching bypass guidance.

A strict site build checks links and inputs but can succeed with misleading visible text. Inspect the rendered parameter, supported-configuration links, and retained headings in addition to checking build success.

## Migration Plan

Land the development correction first. Follow the [stable documentation correction procedure](../../../../docs/development/stable-documentation.md), including verification on the published site, for the guides applicable to the released API.
