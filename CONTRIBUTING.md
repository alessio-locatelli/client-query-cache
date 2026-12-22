# Contributing

Develop inside the Toolbx or Distrobox image, or an equivalent environment with the declared
tools on `PATH`.

## Repository layout

- `.agents/` stores repository skills for Codex.
- `.claude/` exposes repository skills to Claude Code.
- `.github/` contains GitHub workflows and repository automation.
- `development/` contains benchmarks, research harnesses, scripts, and lint rules.
- `docs/` contains public and contributor guides, runnable examples, reports, and upstream specifications.
- `openspec/` contains requirements and change artifacts.
- `src/` contains the Python package and its Rust extension crate.
- `tests/` contains the Python test suite and its fixtures.

Place new files in the existing directory that fits their purpose. Add a top-level
directory only when a tool requires that location or when related files have no
suitable home.

## Prerequisites

For the Toolbx or Distrobox image:

- [Rootless Podman](https://podman.io/docs/installation) and a systemd user session
- [Toolbx](https://containertoolbx.org/install/) with `flatpak-spawn` and a working Flatpak
  portal/session helper, or [Distrobox](https://distrobox.it/#installation)

In an equivalent environment, container-backed recipes need the container runtime described in
[Validate changes](#validate-changes) instead.

## Environment

The image pins its base digest, Python, and tools installed outside DNF. DNF selects
`bash`, `gcc`, `gh`, `jq`, `just`, `rustup`, `uv`, and the Node.js/npm packages from the repositories selected by the base image in `development/Containerfile`
at build time. Renovate maintains `.node-version`; CI reads that file and the
container selects the same Node.js major track. A Node.js update runs the
container build and tool checks. These RPM versions are
unpinned because the selected update bots cannot safely update the Fedora RPM pins:
Renovate’s [RPM parser](https://github.com/renovatebot/renovate/blob/main/lib/modules/datasource/rpm/providers/xml.ts)
omits epochs and architecture filtering.

We accept the loss of identical RPM versions across rebuilds. Fedora updates to
these development tools are expected to have a low risk of breaking the environment.
They are not dependencies of the published library, whose Python dependencies
remain declared separately. Tool updates can still affect installation, validation,
or benchmark results, so validate the rebuilt image before using it.

The image installs Rust through Fedora's `rustup` package instead of Fedora's `rust` and `cargo` packages, which Fedora updates on its own schedule and which cannot provide the `llvm-tools-preview` component that `just setup-rust` installs. The image's rustup defaults to the [selected Rust release](docs/development/native-quality.md#rust-toolchain), including outside the checkout. The rustup, Cargo, and uv interpreter directories are writable by every container user. This lets your host account install a newly selected Rust release on first use, add components with `just setup-rust`, and let `uv python install` rewrite its interpreter marker, all without rebuilding the image. The trade-off is that anything running in the container can modify these toolchains, which suits an image used by one contributor. Rebuilding the image also updates the default outside the checkout. During the build, Fedora's rustup 1.29.0 prints a spurious warning about an existing settings file ([rustup #4744](https://github.com/rust-lang/rustup/issues/4744), fixed in rustup 1.29.1; Fedora update tracked in [bug 2526789](https://bugzilla.redhat.com/show_bug.cgi?id=2526789)).

Installing the project builds its bundled Rust extension in `src/shared-index`, so an environment outside the image also needs [rustup](https://rust-lang.org/tools/install) on `PATH`.

From the host, build the image and create a Toolbx container:

```console
podman build --file development/Containerfile --tag localhost/client-query-cache-dev:0.1.0 .
podman container exists client-query-cache-dev || toolbox create --image localhost/client-query-cache-dev:0.1.0 client-query-cache-dev
```

For Distrobox, use:

```console
podman container exists client-query-cache-dev || distrobox create --image localhost/client-query-cache-dev:0.1.0 --name client-query-cache-dev
```

Inside the container, open the checkout and run:

```console
just setup
```

## Executable updates

See the [executable update inventory and validation commands](docs/development/executable-version-updates.md).
Renovate maintains the latest stable development Python in `.python-version`; the
development image uses that exact patch. Python hook environments retain the
supported 3.14 compatibility baseline independently. The
[Python support policy](docs/development/executable-version-updates.md#python-support-policy)
explains package eligibility and CI release-line selection.

## Validate changes

Inside Toolbx or Distrobox, enable the host Podman socket before the full test suite:

```console
just enable-podman-socket
just tests_and_coverage
```

Outside Toolbx and Distrobox, container-backed recipes use the Docker daemon selected by `DOCKER_HOST` or the default Docker socket; start it before the full test suite.

`just tests_and_coverage` runs the current test suite and reports coverage. Run `just pytest -- -m unit` for
the container-free unit-test tier.

Run `just test-pymongo-min` to test the exact PyMongo minimum declared by the package,
independently of the lockfile. It checks synchronous and asyncio collection reads,
cursors, and bound sessions against disposable MongoDB, using the same host runtime
as the full suite.

Run `just test-pymongo-releases` to run the same tests against every other PyMongo release inside the declared range, apart from the minimum and the locked release. It looks up the releases on PyPI, so it needs network access, and it stops at the first release that fails.

The test suite, benchmarks, and the local service use the MongoDB server pinned in `development/docker-compose.yaml`. Run `just test-mongodb-min` to run the MongoDB-backed library tests against the minimum supported server pinned in `tests/mongodb-minimum/docker-compose.yaml` instead.

To discover focused recipes, run:

```console
just --list | grep -E 'test|coverage'
```

For a specific path, node ID, or other pytest argument, run `just pytest -- <arguments>` — always
include the leading `--`, mirroring `just podman -- <arguments>` below, since some pytest flags
(such as `-q` or `-v`) share a letter with `just`'s own short flags. Run `just lint` and
`just format` for repository quality checks, and run `just ci-lint` after changing GitHub Actions.
Ruff comes from the locked `lint` dependency group: the Prek hooks run it through `uv run`, and editor integrations should use `.venv/bin/ruff`. The project Ruff configuration rejects older releases, so upgrade a standalone Ruff installation or use the project's.

Run `just regenerate-vulture-whitelist` when Vulture reports a false positive. Review the
generated diff before staging it and remove any genuine dead code before regenerating again.
Prek reports `files were modified by this hook` and exits nonzero when regeneration rewrites
the tracked file. Run `just check-vulture-whitelist` to verify the result without rewriting it.
Pull request CI runs this comparison when the pull request changes the whitelist.

See [native Rust quality checks](docs/development/native-quality.md) for the native
lint, dependency-policy, and concurrency-model gates.

Run `just examples` to run every program in [`docs/examples/`](docs/examples/README.md) against a disposable replica set. The first run downloads each example's libraries.

To run a single example or an experiment against a long-lived local replica set, follow the [local MongoDB setup](docs/user/getting-started/installation.md#local-mongodb), using `just podman -- compose -f development/docker-compose.yaml -p "$(basename "$PWD")"` as the command prefix inside the contributor container. Run examples only after the helper exits successfully: until then, the server can reject writes. The replica set listens on `localhost:27017`, which the examples use by default. Podman's `compose` command requires a [compose provider](https://docs.podman.io/en/latest/markdown/podman-compose.1.html) on the host.

See the [CI validation cache inventory](docs/development/ci-validation-caches.md) for the tools run on GitHub Actions and their cache paths.

See [parallel test execution](docs/development/parallel-test-execution.md) for worker defaults,
explicit worker counts, serial troubleshooting, coverage, and log locations.

Run host Podman commands from the contributor container with `just podman -- <arguments>`.

Run `just test-memory` for the opt-in memory regression tier on Linux; it requires no MongoDB.
See the [workload, allocation limits, and calibration guide](docs/development/memory-regression-tests.md).

The integration suite includes [mixed concurrency stress tests](docs/development/concurrency-stress-tests.md).
That guide documents cycle counts and longer local runs.

### Required checks

**Pull request validation** reports these stable checks: **Select validation tiers**, **Prek**, **Prettier, Markdownlint, and OpenSpec**, **Documentation build**, **Rust static checks**, **Rust tests and concurrency models**, **Python compatibility**, **Cache memory regression guard**, **Cache hot-path performance guard**, and **Development container build and tools**. **Python compatibility** fails when any packaging, test, minimum-compatibility, or ARM64 job selected for the pull request does not succeed.

The `main` ruleset requires all of them from GitHub Actions. GitHub accepts a skipped job as passing. Jobs whose inputs did not change skip by design, but a job also skips when a job it depends on fails, so each prerequisite is required itself and its failure blocks merging.

Repository administrators can merge a pull request by bypassing the ruleset. The bypass covers required checks as well as the approval requirement.

## Writing tests

- Use `@pytest.mark.parametrize` when the same test logic should run against multiple input/output cases, instead of duplicating nearly identical test functions.
- Place setup, teardown, and cleanup logic outside the test function, for example in a fixture that yields an object and then cleans up.
- Do not duplicate code across tests, such as `try`/`finally` blocks or inner functions; extract and reuse it.
- Use Hypothesis for invariants and operation-ordering over a real input space, the `faker` fixture for incidental values, including realistic single-instance data, and fixed values only as the [test-value conventions](openspec/specs/test-value-conventions/spec.md) allow.
- Postpone adding defensive code inside `tests/` until a real failure occurs. Fixing a failed test is cheap; maintaining prematurely added pseudo-defensive code costs context and creates false claims about an interface.
- Never mask code with tests for impossible scenarios, mocking, or patching merely to reach 100% coverage: delete code that never runs in a real application, and delete lines in `tests/` that the full suite does not exercise. Do not write tests for helper utilities inside `tests/`.
- Coverage pragmas need a concise rationale. Use `# pragma: no cover` for code that is reachable in production but cannot run in the test environment, such as a branch that depends on CI or other environment properties. Use `# pragma: lax no cover` only for a line whose execution legitimately depends on timing between processes or threads, such as a peer-reset race, and name that timing. A flaky test is a defect to investigate and track, not a reason to exclude the code it exercises; ordinary production paths stay [measured](openspec/specs/test-environment/spec.md#requirement-production-branch-coverage-cannot-regress).

## npm quality options

Sources: [Prettier CLI options](https://github.com/prettier/prettier/blob/3.9.10/docs/cli.md) and
[markdownlint-cli2 options](https://github.com/DavidAnson/markdownlint-cli2/blob/v0.24.0/README.md#command-line).

- `private: true`: The default is false. We override it because this npm project
  supplies development tools and must not be published as a package.
- `scripts.format`'s `prettier --write`: The default is writing formatted content
  to standard output. We override it because this command repairs tracked files.
- `scripts.format:check`'s `prettier --check`: The default is formatting content
  to standard output. We override it because validation must fail on unformatted files.
- Both scripts' `prettier --cache`: The default is false. We override it because
  unchanged files should reuse formatting results during repeated quality runs.
- `scripts.format`'s `prettier --log-level warn`: The default is log. We override
  it because successful per-file formatting messages obscure actionable diagnostics.
- `scripts.format`'s `markdownlint-cli2 --fix`: The default is false. We override
  it because the formatting command should apply supported Markdown repairs.

## Documentation

Edit published guides and assets in `docs/user/`. Repository-only architecture, maintainer notes, decisions, and research live in `docs/development/`; use its [development index](docs/development/index.md) to find them. Only `docs/user/` is published.

For [`context7.json`](context7.json), follow the [rule guidelines](#writing-guidelines) and [documentation selection requirements](openspec/specs/public-library-documentation/spec.md#requirement-context7-selects-public-documentation-sources). See [Context7's library-owner documentation](https://context7.com/docs/library-owners) for configuration fields.

The `check-jsonschema` Prek hook validates `context7.json` against its [official schema](https://context7.com/schema/context7.json), including the 255-character limit for each rule. It runs in the existing CI quality job. Run it directly with `prek run check-jsonschema --files context7.json`.

Configuration changes follow the [development-environment specification](openspec/specs/development-environment/spec.md).
Keep override rationales beside their settings or commands, using shared comments within the owning
file when appropriate. Formats without comments use existing contributor documentation; npm options
are explained [above](#npm-quality-options).
Recheck effective defaults against the selected tool version, presets, wrappers and environment
before adding or removing an option.

Keep one canonical source for each detailed topic. The example command/prerequisite catalogue stays in `docs/examples/README.md`, and runnable programs stay in `docs/examples/*.py`. Hosted example pages include these files with `pymdownx.snippets`, using repository-relative paths and `check_paths = true`. Include program text in Python code blocks; surround snippet-only fences with `<!-- fmt:off -->` and `<!-- fmt:on -->` so [Ruff Markdown formatting](https://docs.astral.sh/ruff/formatter/#markdown-code-formatting) preserves the inclusion directive. Never import or execute examples during a site build. Link the canonical file from each wrapper for repository readers.

Link hosted guidance with relative Markdown paths and heading fragments. Use clearly labelled, explicit GitHub links for source files, checkout instructions, development documentation, and benchmark evidence. Keep revision-pinned evidence links pinned. Do not use GitHub READMEs as substitutes for hosted tutorials or examples. After moving a public page or heading, update local links and Zensical's page/anchor redirect mappings so existing bookmarks still reach hosted guidance.

```console
just docs-serve
just docs-build
```

These commands preview the working tree. The hosted site instead defaults to the latest published release, with a `Development (main)` selector.

The preview prints its local URL and reloads when guides change. The build creates untracked output in `docs/.cache/site/`, fails on missing local pages, headings, or snippets, and uses the locked `docs` dependency group. These commands need no MongoDB, Docker, or hosting credentials. The existing Lychee Prek hook checks authored links and assets. See [Zensical's documentation](https://zensical.org/docs/) for authoring and framework configuration.

After `just docs-build`, inspect `docs/.cache/site/llms.txt` for the public section index and `docs/.cache/site/llms-full.txt` for the combined rendered guidance. Follow the index's URLs to locate page Markdown: directory URLs export `reference/api.md` as `docs/.cache/site/reference/api/index.md`, while Home exports as `docs/.cache/site/index.md`. Snippets are expanded in these files and in the HTML page's **Copy as Markdown** action. All exports stay untracked alongside HTML in `docs/.cache/site/`. See [Zensical's native `llmstxt` documentation](https://zensical.org/docs/compatibility/mkdocs/plugins/#llmstxt) for export settings.

Lychee cannot confirm new hosted routes before publication. Its accepted limitation excludes remote checks for the public section prefixes and the two unpublished edition prefixes; local links still undergo link checking and strict site validation. Inspect README's direct hosted links and the example catalogue's hosted links in the local preview, then inspect the deployed revision after publication. See the [documentation validation limitations](docs/development/ci-validation-caches.md#documentation-validation-limitations).

### Writing guidelines

- Read the README, landing page, and each quick start in isolation as a PyMongo developer discovering the library. Lead with the workload, benefit, and first useful step. Introduce advanced options with a concrete use case and link to their guide. State prerequisites before the relevant step.
- Describe _current_ behavior only, in short, high-level, user-friendly language, in public guides, `--help` text, and other program output. Avoid historical or postmortem framing such as "the old default", "before this flag existed", or "used to qualify for X": a reader who only has the current codebase cannot see the history it implies.
- Do not compete with official documentation: instead of teaching users how to install third-party tools or debug or configure their environment, give a short hint and a reference to the official resource.
- Reserve internals for guides where they explain a decision, procedure, or limitation. Document examples, hints, gotchas, and common misuse patterns.
- When changing terminology, search the repository for the term, variants, and related references, and review matches in context, preserving historical records and unrelated meanings. Use plain language or link unfamiliar terms to their definition at first use on each page.
- Before cutting text, identify the question it answers. Compare the finished and pre-cleanup versions for lost or buried information. Give capabilities, trade-offs, examples, and evidence the prominence their audience and purpose warrant. Link to moved material where readers need it.
- Give performance and freshness claims that affect whether or how readers adopt or configure the library their measured size and a link to the evidence, as the [public documentation specification](openspec/specs/public-library-documentation/spec.md) requires. State implemented behavior, including missing guarantees, without waiting for measurements. Do not present a worst case or failure mode as normal behavior. When evidence for a warning is missing, ask the maintainer instead of writing it unquantified.
- Put exact runtime compatibility minimums in [Installation requirements](docs/user/getting-started/installation.md#requirements). Link to that section from other guides and Context7, and keep the README links distinct for the published package and a checkout of `main`.
- Put option definitions, defaults, validation, and fallback rules in the API reference. Show the option in use in tutorials and link to the contract. Explain a support exclusion or surprising limitation when it affects a reader's decision. Verify the reason against its source and link to the canonical explanation or relevant issue. Ask the maintainer if the evidence is missing.
- Put inline code containing a pipe, such as `str | None`, in a parameter list or paragraph. GitHub can render an escaped pipe inside a table cell while the site shows the backslash. Preview the page on GitHub, then use `just docs-build` to inspect the visible text, headings, links, and exported Markdown.
- Update an existing Context7 rule when its instructions become inaccurate or incomplete. Add a new rule only when it prevents a realistic coding-agent mistake that existing rules do not adequately address; consolidate or remove overlapping rules rather than accumulating additions, and keep detailed behavior in the canonical guides.

### Inspect both editions

```console
just docs-build-editions
python -m http.server --directory docs/.cache/site
```

The combined build uses exact local Git refs and writes one untracked artifact to `docs/.cache/site/`. Open `/` to follow the stable default; the selector offers exactly `Latest release (X.Y.Z)` and `Development (main)`. Local serving uses the site root, so existing direct page links and edition switching also work. Ordinary preview commands remain useful for uncommitted prose; combined builds use committed snapshots. Rendering uses standard temporary storage, including `TMPDIR` overrides, without requiring write access to the checkout parent. Complete output is staged beside `docs/.cache/site/` before replacement. Installation failure restores the previous artifact; if restoration also fails, the error identifies a recoverable `.docs-previous-*` sibling outside temporary-directory cleanup. Preserve that directory until you have recovered its contents.

After `just docs-build-editions`, root `docs/.cache/site/llms.txt` is a byte-for-byte copy of stable guidance; its page links point into `/stable/`. Enabled combined output is copied to the root using the stable policy’s filename, normally `docs/.cache/site/llms-full.txt`. Inspect `docs/.cache/site/stable/llms.txt` and `docs/.cache/site/dev/llms.txt`, each edition’s configured combined output, and their linked page Markdown to check the independent corpora. For example, API exports live at `docs/.cache/site/stable/reference/api/index.md` and `docs/.cache/site/dev/reference/api/index.md`. Each edition uses its own native export settings and offers **Copy as Markdown**. Root exports follow the stable policy, including its combined-output filename or disabled state.

See [Correct the stable documentation](docs/development/stable-documentation.md) for release selection, local reproduction, and publication of corrections. The maintained [mike integration](https://zensical.org/docs/compatibility/mkdocs/mike/) owns version metadata and selection; Zensical renders both editions and root redirects.

Pull requests affecting site inputs run **Documentation build** after **Prek** and **Prettier, Markdownlint, and OpenSpec**; see [required checks](#required-checks). Guide-only Markdown changes do not select Python or database tests, including guides whose examples the test suite runs; see the [documentation validation limitations](docs/development/ci-validation-caches.md#documentation-validation-limitations).

### Publishing

An administrator must select **GitHub Actions** as the Pages publishing source and restrict the `github-pages` environment's deployment branches to `main`. Review any environment approval requirements before rollout. See GitHub's [Pages workflow setup](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages) and [environment protection guidance](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments). Public repositories can use the free project URL, `https://alessio-locatelli.github.io/client-query-cache/`, without a custom domain.

**Publish documentation** runs after relevant `main` changes, main-only manual dispatch, or successful completion of **Publish to PyPI**. Failed/cancelled publication runs cannot deploy. It always checks out trusted `main` controller code and resolves GitHub’s current latest published non-draft, non-prerelease release. A delayed older release completion therefore builds the current stable edition. It never consumes code or artifacts from the triggering run. Both committed source snapshots and root redirects must build before one complete artifact is uploaded; a newer eligible run requests cancellation of the queued or running one instead of waiting behind it, and the site keeps its previous content until the newer deployment succeeds. Runs that are ineligible to publish never cancel or replace an eligible run. It uses GitHub's token and OIDC; no personal token is needed. Build and hosting configuration failures remain visible workflow failures. To redeploy, [run the workflow manually](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow) with `main` selected; other branches cannot publish. GitHub decides when a cancelled run is released; if a run stays queued after cancellation, an administrator can [force-cancel it](https://docs.github.com/en/rest/actions/workflow-runs#force-cancel-a-workflow-run) with `gh api --method POST repos/alessio-locatelli/client-query-cache/actions/runs/<run-id>/force-cancel`. For `--method POST`: The default is GET without request fields. We override it because force-cancellation requires POST ([`gh api`](https://cli.github.com/manual/gh_api)).

To roll back, revert the faulty controller/configuration on `main` and redeploy a complete working artifact. Preserve published package tags and stable-source provenance; do not substitute development guides for released behavior. If no working site exists, an administrator can disable the workflow and Pages hosting. Repository Markdown remains available.

## Changelog

Follow the editing policy in the HTML comment at the top of the [changelog source](CHANGELOG.md?plain=1).

## Benchmarks and artifacts

These guidelines apply to benchmarks, stress tests, reports, research notes, experimental scripts, and similar artifacts outside the package.

- **Right-size workloads.** Choose iterations, payload sizes, concurrency, and duration based on the behavior being tested. Start with the smallest representative workload and increase it only when necessary to exercise the target condition, reduce measurement noise, or establish reproducibility. Avoid arbitrary oversized workloads.
- **Stop when evidence is sufficient.** For benchmarks, use repeated measurements to establish a stable result or report inconclusive findings. For stress tests, verify that the targeted conditions are actually exercised and repeat runs as needed to establish reliability. Do not waste resources chasing precision that cannot affect the engineering decision.
- **Document meaningful limits.** For maintained benchmarks and stress tests, document the workload configuration and rationale for its size or duration, including observed variability where relevant. Reassess legacy workloads when modifying them, especially when their execution costs appear disproportionate to their value.
- **Track a file** when it provides lasting value for future maintenance, engineering decisions, understanding non-obvious design constraints, diagnosing problems, or reproducing important behavior. **Use the PR description** for concise findings, decisions, or reproduction instructions that matter to reviewing the change but do not justify a tracked file; summarize rather than copy temporary artifacts. **Add nothing** to the repository or PR description when it provides neither lasting maintenance value nor meaningful review value, and keep disposable experiments and intermediate outputs local.
- **Measure current versions.** Run new or repeated measurements with the latest stable MongoDB server, PyMongo and Python releases. Update the repository pins in a separate pull request before measuring. If the latest release has a known critical bug or regression, use the previous one and record the exception with a link to its tracking issue.
- **Delete superseded results.** When a new measurement replaces a tracked report or section, delete the old one and update links to it. Preserve findings, decision evidence and measurement dimensions that the new measurement does not replace, or link them at their last revision. Git history keeps the rest.
- **Audit reports before each minor or major release.** In a separate pull request, review every report and research note under `docs/development/`, whenever it was written. A decision record, negative result or frozen protocol stays while the decision it supports holds. Repeat a measurement that a public guide or a current decision cites when its measured code path, a dependency or a default has changed since it was measured, following _Measure current versions_; a report whose evidence still holds needs no rerun. Delete a measurement that no current decision or guide depends on, following _Delete superseded results_. Link each remaining report from the [development index](docs/development/index.md) or from the document that relies on it. Reproduction commands must run on the current checkout unless they name a historical revision to check out; keep that revision's paths, and keep a frozen registration's protocol unchanged.
- Keep raw benchmark and diagnostic outputs untracked, regardless of size: they can be regenerated. Track only a concise prose summary in Markdown, including the commands needed to reproduce the measurements.
- Track a JSON file only when it is genuinely important for future developers, such as a fixed reproduction configuration, and keep it under 200 lines. Do not minify or reformat large payloads to evade this limit.

## Real-server benchmark

`just tests_and_coverage` and `just pytest` include a benchmark that measures the cache's benefit
against a real, externally hosted MongoDB deployment — for example, a free-tier
[MongoDB Atlas](https://www.mongodb.com/cloud/atlas/register) cluster. It reads a connection string
from `REAL_MONGODB_URI` in an optional `.env` file at the repository root. Use the
[example environment file](docs/.env.example) as a template. The test recipe passes the file to
`uv` when it exists. Without a configured `.env`, or in CI, the benchmark skips with an explicit
reason and every other test still runs.

Keep code that only this benchmark runs, such as its fixtures and cleanup, in `tests/benchmark/real_server/test_cache_benefit.py`, which coverage omits. CI skips the benchmark, so code elsewhere that only it runs passes the 100% coverage gate locally with `.env` and fails it in CI.

Run just this benchmark with:

```console
just pytest -- -n 0 tests/benchmark/real_server/test_cache_benefit.py
```

For `-n 0`: The default is the configured automatic worker count. We override it because latency
measurements must run without competing workers ([pytest-xdist distribution](https://github.com/pytest-dev/pytest-xdist/blob/v3.8.0/docs/distribution.rst)).

For a serial run, search `.cache/pytest/pytest.log` for the test's name to find its logged results,
including any Atlas bandwidth metrics described below.

Run it serially for isolated measurements. In an ordinary parallel full-suite run it competes
with other test workers, and its evidence lands in that worker's `.cache/pytest/pytest-gw*.log` file.

If `.env` also sets `REAL_MONGODB_ATLAS_PROJECT_ID` to your MongoDB Atlas project's ID, and the
[Atlas CLI](https://www.mongodb.com/docs/atlas/cli/current/) is installed and authenticated, the
benchmark additionally collects that project's network-bandwidth metrics covering its combined
cached-and-uncached read phases and logs them for your own inspection. This evidence never gates the
benchmark's pass/fail result: without `REAL_MONGODB_ATLAS_PROJECT_ID`, without the Atlas CLI, or if a
metrics call fails, the benchmark logs the gap and continues running as usual.

A small shared-tier deployment's metrics only refresh every few minutes, on an irregular interval,
and the freshest couple of minutes never have a sample yet by the time the benchmark asks — so this
evidence frequently reads as all zero, and even a non-zero reading is dominated by the deployment's
ambient baseline traffic rather than this specific run's few seconds of reads and writes. A zero or
unchanged reading here does not mean the cache did something wrong; it means this tier's metrics are
too coarse to isolate a single local benchmark run. Look for a real bandwidth anomaly on a longer
timescale in the Atlas UI instead of from a single run's logged evidence.

## Latency chart

The README and the [benchmark guide](docs/user/benchmarks/index.md#illustrative-read-latency) show one read-latency chart in a light and a dark variant. Regenerate both after changes that can affect read latency:

```console
just latency-chart "Atlas M0"
```

The argument names the deployment behind `REAL_MONGODB_URI`; the chart labels its direct-read row with it, because the benchmark cannot verify the deployment type.

The recipe takes the local direct read from the `read_heavy-small` report of a fresh [stream cost benchmark](docs/user/benchmarks/stream-cost.md#reproduce) run, the remote direct read from the [real-server benchmark](#real-server-benchmark)'s logged median, and the cached read from `development/benchmarks/cached_hit_latency.py`. It then rewrites `docs/user/assets/benchmark-latency-light.svg`, `docs/user/assets/benchmark-latency-dark.svg` and the chart's alternative text in both documents, and prints the directory that holds the raw benchmark output. It needs the container runtime described in [Validate changes](#validate-changes) and a configured `REAL_MONGODB_URI`; when the real-server benchmark skips, rendering fails with an explanatory error. Direct reads vary between runs: inspect the diff and rerun when a value looks like noise.

To re-render from existing measurements, for example after a style change, pass a retained stream-cost report, a log that contains a real-server run, and a cached-hit report:

```console
uv run -- python development/scripts/render_latency_chart.py --local-report <report-dir>/read_heavy-small.report.v1.json --real-server-log .cache/pytest/pytest.log --remote-deployment "Atlas M0" --cached-hit-report <report-dir>/cached-hit-latency.json
```

Change colors, labels and layout in `development/scripts/render_latency_chart.py` instead of editing the SVGs. Keep a single cached-read bar measured on a busy CPU; see the [latency chart composition decision](docs/development/decisions/latency-chart-composition.md) before changing what the chart measures. Both documents select the variant with `#gh-light-mode-only` and `#gh-dark-mode-only` image fragments, which follow GitHub's appearance setting and the documentation site's appearance toggle. Do not switch the README to `<picture>` despite GitHub's deprecation of the fragments: its `prefers-color-scheme` source follows the operating system's theme, so readers whose GitHub theme differs from it see the wrong variant ([community report](https://github.com/orgs/community/discussions/210983)). Keep the README's chart paths repository-relative; see the [README chart path decision](docs/development/decisions/repository-relative-readme-chart.md).

## Release verification

`just verify-release` builds the source and wheel distributions, installs each into its own isolated environment, and imports the public synchronous and asyncio API from each installation — the same check the "Static checks, packaging, and isolated install" CI job runs on every pull request that changes Python files, `pyproject.toml`, or `uv.lock`. It publishes nothing and needs no credentials.

The wheel is built with profile-guided optimization, which needs rustup's `llvm-tools` component (`just setup-rust` installs it) and compiles the extension three times; see the [release build](docs/development/native-quality.md#release-build).

Pass a candidate release tag to also check it against the version declared in `pyproject.toml`:

```console
just verify-release v1.2.3
```

A mismatch fails with an actionable error; a match succeeds without creating a tag or any other release state.

The same check is also available as the manual "Release verification" GitHub Actions workflow (`workflow_dispatch`, with an optional `tag` input) for verifying a candidate release from the GitHub UI or `gh workflow run` without a local checkout. It runs on native hardware for each [supported architecture](docs/user/getting-started/installation.md#requirements) and retains the verified artifacts for inspection. The local command verifies the current machine’s architecture.

## Releasing

Before the first release, complete the [one-time PyPI publishing setup](docs/development/pypi-publishing-setup.md).

### Per-release steps

Before a minor or major release, merge the [report audit](#benchmarks-and-artifacts).

1. Bump the `version` field in `pyproject.toml`'s `[project]` table to the new `X.Y.Z`.
2. In `CHANGELOG.md`, rename the populated `## Unreleased` heading to
   `## [X.Y.Z] - YYYY-MM-DD` and insert `<!-- ## Unreleased -->` above it.
   If the placeholder is already commented out, add the dated section below it.
3. Commit these changes.
4. Validate that exact commit on stable CPython 3.15 before publishing support for
   that release line. Select an exact stable patch in `UV_PYTHON` and run the
   existing packaging and test commands:

   ```console
   export UV_PYTHON=3.15.0
   uv sync --locked --all-groups
   uv run -- python -c 'import sys; print(sys.version); print(sys.version_info); assert sys.version_info[:3] == (3, 15, 0) and sys.version_info.releaselevel == "final"'
   uv run -- mypy --install-types
   just typecheck-examples
   uv run -- prek run slotscheck --all-files
   just verify-release
   just tests_and_coverage
   ```

   Use the uv version pinned in `.github/actions/setup-toolchain/action.yml`;
   update the pin through a reviewed change if its catalogue lacks the stable
   download. A floating `3.15` request can select a release candidate, whose
   results do not satisfy release acceptance.

   After testing, retain an acceptance record outside the tested checkout, such
   as CI logs and a job summary. Record the tested commit SHA, full `sys.version`
   and `sys.version_info`, uv version, validation commands, and their results.
   Require a clean checkout of the recorded commit so uncommitted changes cannot
   invalidate that evidence.

5. Tag the validated commit: `git tag vX.Y.Z`.
6. Push the tag: `git push origin vX.Y.Z`.

Pushing the tag triggers the `publish.yml` workflow, which builds and verifies the release artifacts on every supported architecture, signs their [SLSA build provenance](docs/user/getting-started/installation.md#verify-release-provenance) and checks it, and creates a draft GitHub Release. It then pauses for the `pypi` environment's required reviewer to approve before uploading to PyPI and publishing the GitHub Release.

Link the acceptance record from the publishing run's `pypi` approval context.
Before approving, the reviewer must compare its tested commit with the release
tag's resolved commit and confirm the interpreter is stable CPython 3.15. Refuse
publication if stable validation is unavailable or failed, the record is absent,
the interpreter is a prerelease, or the tested revision differs from the tag.

### Failed releases

Never delete a pushed release tag or recreate it at another commit: re-running an earlier run signs that run's original commit under the same tag name, and the provenance verification policy checks the tag name rather than the commit. Before acting on any failure, check which files PyPI holds for the version at `https://pypi.org/pypi/client-query-cache/X.Y.Z/json` (HTTP 404 means none). Compare their filenames and `urls[].digests.sha256` values with the `sha256sum` of the run's artifacts, downloaded with `gh run download <run-id> --pattern 'dist-*'`. Then choose the matching case:

- PyPI holds no file of the version, and the failure is a transient outage: re-run the failed jobs of the same run with `gh run rerun <run-id> --failed`. The tag and commit stay unchanged, so this is allowed.
- PyPI holds no file, and the failure needs a fix on `main` or the approval was rejected: keep the tag, delete any draft with `gh release delete vX.Y.Z --yes` (which keeps the tag), fix the problem on `main`, and release the next patch version. Bump `pyproject.toml` and rename the unpublished `CHANGELOG.md` section to the new version and date.
- PyPI holds every distribution with matching filenames and digests: never re-run `publish`. If only `publish-github-release` failed, re-run it with `gh run rerun <run-id> --failed`. If `publish` itself reported failure, publish the draft with `gh release edit vX.Y.Z --draft=false`. Then start the documentation workflow with `gh workflow run docs.yml --ref main`, because it publishes the stable edition only after a successful publish run. Confirm with `gh run watch` that its deployment succeeds. Never delete the tag or the release.
- PyPI holds only some distributions, or any digest differs: never re-run `publish`, because PyPI rejects the filenames it already accepted. [Yank](https://docs.pypi.org/project-management/yanking/) the incomplete version on PyPI. Then keep the tag, delete the draft, and release the next patch version, as in the second case.
