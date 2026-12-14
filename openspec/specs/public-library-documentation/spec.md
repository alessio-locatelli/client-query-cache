# public-library-documentation Specification

## Purpose

This capability gives public users accurate, evidence-backed documentation for the implemented MongoDB client-side cache and its operating boundaries.

## Requirements

### Requirement: Public documentation describes only implemented behavior

The README and public guides SHALL collectively identify the audience, supported Python and MongoDB topology, installation, stable quick starts, lifecycle, consistency, recovery, capacity, security boundaries, and non-goals. Commands and examples SHALL be verified against the implemented public API.

#### Scenario: A new user follows the quick start

- **WHEN** a user follows the documented supported quick start
- **THEN** it uses only published public APIs and states the replica-set or sharded-cluster prerequisite for change streams

### Requirement: Operations guidance exposes trade-offs and limits

Public guides SHALL cover system requirements, capacity, retry/error handling, observability, security, recovery, and performance, with versioned benchmark evidence and no promise of instantaneous or universally beneficial coherence. Practical deployment guidance SHALL be hosted; internal architecture, engineering decisions, and research SHALL remain repository-only development documentation.

#### Scenario: An operator evaluates a workload

- **WHEN** an operator reads the workload guidance
- **THEN** it can identify the read/write, topology, document-size, and stream-health factors that determine whether the cache is appropriate

#### Scenario: An operator plans a deployment

- **WHEN** an operator reads the public operations section
- **THEN** it can determine manager and client ownership, process-local memory and stream costs, security limits, recovery behavior, and monitoring options without reading internal design or research documents

### Requirement: Public documentation is available as a free hosted site

The library SHALL provide a public HTTPS documentation site usable without an account, paid hosting plan, or custom domain. README and package metadata SHALL identify its URL. The site SHALL offer latest stable release and development editions, default to stable, and clearly identify the release version or `main` state being documented.

#### Scenario: A reader discovers the documentation

- **WHEN** a reader follows the documentation link from the README or package metadata
- **THEN** the reader can open the public site without authentication and identify the release version or development state it documents

### Requirement: Documentation navigation supports common reader tasks

The site SHALL provide a landing page and populated sections for getting started, usage, benchmarks, examples, reference, and operations. It SHALL support full-text search, mobile navigation, keyboard access to navigation and search, light/dark appearance selection, readable code blocks, heading permalinks, and Previous/Next footer links in the configured reading order.

#### Scenario: A reader locates an API option

- **WHEN** a reader searches for `max_await_time_ms`
- **THEN** the search returns relevant API guidance and allows the reader to open that section

#### Scenario: A reader uses a small screen or keyboard

- **WHEN** a reader navigates on a mobile viewport or uses only a keyboard
- **THEN** the reader can open navigation, reach the API guide, use search, and read code without page-wide horizontal overflow

#### Scenario: A reader selects an appearance

- **WHEN** a reader switches between light and dark appearances
- **THEN** text, links, and code remain legible in the selected appearance

#### Scenario: A reader finishes a guide

- **WHEN** a reader reaches the end of an installation or tutorial page
- **THEN** the footer provides the next page in the reading order without generic onward-navigation paragraphs duplicating it

### Requirement: Published guides preserve canonical sources and working links

The site SHALL render repository-readable canonical Markdown guides. Each detailed public explanation or procedure SHALL have one canonical source. Other pages SHALL omit duplicate explanations and link to that source where useful. They MAY include concise summaries and contextual guidance that serve a distinct reader need. Build-time inclusion SHALL reuse canonical text, example instructions, and executable examples.

#### Scenario: A contributor updates a canonical guide

- **WHEN** a contributor changes an API, operations, or performance Markdown guide
- **THEN** the next site build renders that source without requiring an update to a duplicate guide

#### Scenario: A contributor updates canonical content

- **WHEN** a contributor changes canonical example instructions or executable example code used by a page
- **THEN** the next site build renders that revision without requiring the contributor to edit a duplicate copy

#### Scenario: A tutorial uses an API option

- **WHEN** a tutorial demonstrates an option defined by the API reference
- **THEN** the tutorial shows how to use it in context and links to the reference for its definition, defaults, and limits

### Requirement: Public Markdown renders correctly on GitHub and the site

Markdown shared by GitHub and the published site SHALL display its intended structure and visible text in both renderers. Contributor guidance SHALL record verified rendering pitfalls and portable forms and SHALL describe how to inspect affected output in both renderers.

#### Scenario: An API type contains a literal pipe

- **WHEN** the API reference renders the optional string type on GitHub and on the published site
- **THEN** both render the code as `str | None` with the pipe intact and no visible escape character

### Requirement: Published documentation links resolve under the project subpath

Published page links, heading links, and bundled assets SHALL resolve under the hosting project's URL subpath. Previously published public guide pages and their documented headings SHALL continue to reach relevant hosted guidance after moves or splits.

#### Scenario: A reader follows related guidance

- **WHEN** a reader follows an API-to-operations heading link on the hosted site
- **THEN** the destination opens the corresponding rendered guide and heading under the project URL subpath

#### Scenario: A reader opens a bundled asset

- **WHEN** a reader opens a guide containing a bundled asset on the hosted site
- **THEN** the asset resolves under the hosting project's URL subpath

#### Scenario: A reader follows an existing bookmark

- **WHEN** a reader opens a previously published API, architecture-and-operations, or performance page URL or documented heading URL
- **THEN** the reader reaches the corresponding public content on the site after the restructure, including a public explanation when a former heading described internal design

### Requirement: Repository references resolve to their source destinations

References to contributor instructions, explicit example-source links, and versioned benchmark evidence SHALL resolve to their repository destinations.

#### Scenario: A reader follows benchmark evidence

- **WHEN** a reader follows a benchmark evidence or explicitly identified example-source link from the hosted site
- **THEN** the destination is the intended repository file or directory rather than an absent site page

### Requirement: Development material stays outside hosted content

Maintainer and research documents SHALL remain repository references and SHALL be excluded from hosted content and search. Relevant technical guides MAY link to them contextually on GitHub. OpenSpec planning artifacts and library source trees SHALL not be published as site content.

#### Scenario: A reader searches for maintainer notes

- **WHEN** a reader searches the hosted site for a development-only research or publishing-setup document
- **THEN** that document is absent from the search index and published content

#### Scenario: A contributor builds the site

- **WHEN** a contributor builds the hosted documentation
- **THEN** OpenSpec planning artifacts and library source trees are absent from the published content

### Requirement: Contributors can preview and build documentation reproducibly

Contributors SHALL have one documented command for local live preview and one for a clean strict static build using committed dependency versions. Neither operation SHALL require MongoDB, Docker, hosting credentials, or changes to runtime dependencies. Generated site output SHALL remain untracked.

#### Scenario: A contributor previews a guide

- **WHEN** a contributor starts the documented preview command and edits a guide
- **THEN** the guide can be inspected locally with the site's navigation and theme

#### Scenario: A contributor builds documentation locally

- **WHEN** a contributor runs the documented clean strict build
- **THEN** it uses committed dependency versions without requiring MongoDB, Docker, hosting credentials, or changes to runtime dependencies, and its output remains untracked

### Requirement: Documentation validation reports invalid inputs

Invalid configuration, missing page targets, and missing heading targets SHALL produce visible failures in the strict build. The existing Lychee quality gate SHALL reject missing authored asset targets.

#### Scenario: Documentation configuration is invalid

- **WHEN** a contributor builds documentation with invalid configuration
- **THEN** the strict build exits unsuccessfully with a visible diagnostic

#### Scenario: A documentation link is broken

- **WHEN** a contributor builds documentation containing a missing local page or heading target
- **THEN** the strict build exits unsuccessfully with a visible diagnostic

#### Scenario: An authored asset is missing

- **WHEN** a contributor runs the existing Lychee quality gate against a guide containing a missing local asset
- **THEN** the gate exits unsuccessfully with a visible missing-file diagnostic

### Requirement: Documentation separates public and development sources

Public and development documentation SHALL occupy distinct, descriptively named subdirectories of `docs/`.

#### Scenario: A contributor locates documentation sources

- **WHEN** a contributor opens `docs/`
- **THEN** descriptive subdirectories distinguish published user guidance from repository-only development documentation

### Requirement: Documentation input selection follows canonical content

Documentation validation and publication SHALL select canonical site inputs, including example prose, code, and versioning inputs. Successful stable package publication SHALL refresh stable guidance; `main` inputs SHALL refresh development guidance. Development-only documentation SHALL NOT select site builds or publication. Public-guide-only Markdown SHALL NOT select Python package or database tests. Strict-build failures and least-privilege publication boundaries SHALL remain effective.

#### Scenario: An example included in the site changes

- **WHEN** a change modifies example instructions or executable source rendered on the site
- **THEN** documentation validation selects a build and the publication workflow recognizes the changed input on the default branch

#### Scenario: A maintainer note changes

- **WHEN** a change modifies only repository-only development Markdown
- **THEN** ordinary documentation formatting and link checks remain applicable, but the change does not select a site build or publication

### Requirement: README provides a concise entry point

The README SHALL contain a descriptive heading, accurate badges, a concise value proposition, a tiny usage example, and a few useful references including a direct hosted quick-start link. It SHALL include installation, linked caching prerequisites, and an asynchronous-invalidation caveat. Optional features SHALL stay brief. Detailed tutorials, configuration, and benchmark analysis SHALL remain in canonical guides rather than README sections or a full documentation index.

#### Scenario: A reader starts from the repository or package page

- **WHEN** a reader opens the README
- **THEN** they can identify the library's purpose, install it, understand essential caching prerequisites and consistency limits, and reach the hosted tutorial without reading a complete API or operations guide

### Requirement: README communicates supported benefits

The README opening SHALL identify the audience and concrete benefits before setup instructions. Claims about production readiness, quality, or performance SHALL be supported by current code, tests, automation, or recorded measurements. It SHALL NOT invent adoption, maturity, benchmark results, or universal performance guarantees.

#### Scenario: A reader evaluates the library

- **WHEN** a reader scans the README opening
- **THEN** they can see why the library is useful and what evidence supports its quality claims without reading internal implementation details

### Requirement: README presents illustrative latency evidence

The README SHALL reuse the public benchmark guide's illustrative read-latency chart after the value proposition and before the quick start. Its title and accessible description SHALL identify the comparison as illustrative, and the chart SHALL identify the measured deployments. A short caption SHALL state that results vary and link to the benchmark guide for methodology and limitations without repeating information visible in the chart.

#### Scenario: A reader evaluates cached-read latency

- **WHEN** a reader scans the README's performance illustration
- **THEN** they see the local MongoDB and Atlas M0 measurements as illustrative results and can reach their methodology without a full benchmark explanation in the README

### Requirement: Latency chart follows the reader's appearance

The illustrative read-latency chart SHALL have light and dark variants. The README and the benchmark guide SHALL show the variant matching the reader's appearance.

#### Scenario: A reader uses a dark appearance

- **WHEN** a reader views the README on GitHub or the benchmark guide on the documentation site with a dark appearance
- **THEN** the dark chart variant is shown instead of the light one

### Requirement: Latency chart shows one cached-read value

The latency chart SHALL show a single cached-read value for both deployments, measured as the median of cache hits without concurrent writes on a CPU that was busy immediately before measurement.

#### Scenario: A maintainer regenerates the chart

- **WHEN** the chart is regenerated
- **THEN** it shows one cached-read bar labelled for either deployment, whose value does not depend on CPU idle time before measurement

### Requirement: Latency chart is regenerated from benchmark measurements

A repository command SHALL regenerate both latency chart variants and their accessible descriptions in the README and benchmark guide from current benchmark measurements.

#### Scenario: A maintainer refreshes the chart

- **WHEN** a maintainer runs the chart regeneration command with a configured real deployment
- **THEN** both variants and the documents' accessible descriptions show the new measurements

### Requirement: README shows one minimal usage example

The README SHALL show one short, copyable example using public APIs to construct a client and cache manager and repeat a cached read. It SHALL demonstrate correct cleanup and keep advanced options, full tutorials, and alternate execution models in the public guides. Comments SHALL NOT promise a cache hit regardless of stream health or concurrent writes.

#### Scenario: A reader tries the sample

- **WHEN** a reader uses the sample on a supported MongoDB deployment
- **THEN** the example shows the cached-read API and closes the manager before the client without requiring undeclared credentials or pre-existing application code

### Requirement: README omits redundant platform guidance

The README SHALL NOT explain standard GitHub or documentation-site navigation, reproduce the site's navigation catalogue, or add links solely to duplicate GitHub's Contributing, License, or Code of Conduct controls. References SHALL help readers evaluate or use the library rather than describe familiar interface controls.

#### Scenario: A reader follows documentation references

- **WHEN** a reader reaches the README references
- **THEN** they find a few useful destinations without instructions for switching documentation editions, using site navigation, or locating repository metadata

### Requirement: Hosted learning journeys are self-contained

Readers SHALL proceed from installation through synchronous or asyncio usage, workload evaluation, integrations, and API details on rendered site pages. Hosted tutorials and examples SHALL NOT substitute GitHub READMEs for guidance. Examples SHALL show prerequisites, commands, integration explanations, and relevant code. External source, checkout, upstream-documentation, and benchmark-evidence links SHALL be explicitly identified.

#### Scenario: A reader learns the library on the site

- **WHEN** a reader follows getting-started and usage navigation from the landing page
- **THEN** installation and complete synchronous and asyncio quick starts render on the site, with manager cleanup, raw writes, cursor-returning reads, and eventual invalidation explained

#### Scenario: A reader studies an integration

- **WHEN** a reader opens the site's examples section
- **THEN** delivered examples have hosted prerequisites, run commands, explanations, and relevant integration code, while optional links to source files are clearly identified

### Requirement: Stable documentation matches the published package

The stable edition SHALL describe the latest published non-prerelease package and identify its version. Development-only API changes SHALL NOT appear as stable guidance. Stable guides and examples SHALL use the tagged snapshot or a correction commit descended from it whose tree differs only under the public guide and example directories. Drafts, prereleases, and failed package publication SHALL NOT advance the stable edition.

#### Scenario: Development gains an unreleased option

- **WHEN** an API change exists on `main` but not in the latest published stable package
- **THEN** it appears only in development documentation

#### Scenario: A release is published successfully

- **WHEN** a newer stable package and its corresponding GitHub Release are published
- **THEN** the default edition documents that release and identifies its version

#### Scenario: A release is not ready for stable users

- **WHEN** a release is a draft, prerelease, or failed package publication
- **THEN** it does not replace the stable edition

#### Scenario: Maintainers correct a released guide

- **WHEN** a compatible backport is published for the current stable release
- **THEN** the stable edition and its root exports use the corrected guidance under the same package version and its source links identify the backport commit

### Requirement: Edition selection preserves usable navigation

Readers SHALL be able to switch between exactly two visible editions from the documentation UI. Site links and search results SHALL remain within the selected edition. Switching SHALL retain the page when present in both editions, otherwise open the destination edition’s landing page. Existing unversioned public page and heading links SHALL continue to reach relevant stable guidance.

#### Scenario: A reader changes edition

- **WHEN** a reader selects development from the stable API page or switches back
- **THEN** the corresponding destination API page opens without mixing search results from the other edition

#### Scenario: A page is absent in the selected edition

- **WHEN** a reader switches editions from a page absent in the destination
- **THEN** the destination edition opens at its landing page

#### Scenario: A reader uses an existing direct link

- **WHEN** a reader opens an unversioned public page or documented heading URL
- **THEN** it reaches the relevant stable page and heading after edition publication

### Requirement: Installation guidance stays focused

The installation page SHALL cover requirements, installation, provenance verification of downloaded distributions, and the project’s local setup without repeating the landing-page introduction. Tutorials SHALL start with their example context rather than instructions to install the library. Generic “Continue with” paragraphs and a “First cached read” link list SHALL NOT substitute for footer navigation. Contextual links explaining code, limits, or errors SHALL remain available.

#### Scenario: A reader follows the installation journey

- **WHEN** a reader opens installation and continues to a tutorial
- **THEN** each page introduces its own task without repeating the product description, installation reminder, or next-page catalogue

### Requirement: Caching prerequisites are explicit

The canonical installation guidance SHALL state that caching requires MongoDB 8.0+ on a replica set or sharded cluster, with database change-stream access. It SHALL explain that standalone servers and older MongoDB versions perform uncached reads through PyMongo. It SHALL NOT describe this as varying caching “effectiveness” or merely restate PyMongo deployment support.

#### Scenario: A reader checks a local standalone server

- **WHEN** a reader starts at the README or installation requirements to check a standalone MongoDB server
- **THEN** they learn that its reads bypass the cache, can follow the requirements explanation, and can identify how to enable caching locally

### Requirement: Public compatibility versions have one authored source

Each exact compatibility version SHALL have one authored public source per edition. README, other public guides, and Context7 SHALL direct readers to the applicable source when the exact version matters. Edition-local links SHALL stay within that edition. The README SHALL identify its quick start as targeting the published package and direct readers installing from `main` to the development requirements.

#### Scenario: A support minimum changes

- **WHEN** a compatibility minimum changes for a documentation edition
- **THEN** the new minimum requires one public documentation edit for that edition and is reachable from every entry point that directs readers to it

#### Scenario: The released package and main have different requirements

- **WHEN** readers use the README to install the published package or build from `main`
- **THEN** they can distinguish the two paths and find the requirements for the version they are installing

### Requirement: Material support limitations have a documented reason

Significant compatibility exclusions and non-obvious behavioral limitations SHALL have a brief, evidence-backed reason when it helps readers evaluate, configure, or use the library. The guide SHALL state the reason or link to a canonical explanation or a relevant open or closed GitHub issue. If evidence for a needed reason is missing, contributors SHALL ask the maintainer how to proceed.

#### Scenario: A reader checks a support exclusion

- **WHEN** a reader encounters a significant compatibility exclusion or a non-obvious limitation that affects a practical decision
- **THEN** they can find the specific reason or decision record from that claim, with the scope of any tracked support work accurately represented

#### Scenario: A reader looks up accepted values

- **WHEN** a routine API constraint has no rationale that would inform a reader's decision
- **THEN** the documented accepted values and resulting behavior are sufficient

### Requirement: Local evaluation has a documented replica-set setup

The hosted installation guide SHALL identify the repository’s Compose file as an example local single-member replica-set setup, provide the project commands and connection string needed by its tutorials, and explain readiness and shutdown. Third-party tool installation SHALL link to official documentation. Local setup SHALL NOT be described as production deployment guidance.

#### Scenario: A reader tries caching locally

- **WHEN** a reader follows the project’s local setup from a checkout
- **THEN** they can start the configured replica set, establish that initialization succeeded, run a tutorial against it, and stop the services

### Requirement: Documentation replacement preserves previous output

Documentation assembly SHALL stage replacement output on the destination filesystem. If installation fails, it SHALL restore the previous complete artifact. If restoration also fails, the previous artifact SHALL remain recoverable outside automatic cleanup and the failure SHALL identify its location. A failed build SHALL NOT silently discard previous output.

#### Scenario: Installation fails after previous output is moved

- **WHEN** replacement installation fails after the previous artifact is backed up
- **THEN** the previous complete artifact is restored and the build reports failure

#### Scenario: Restoration also fails

- **WHEN** the previous artifact cannot be restored after installation fails
- **THEN** it remains available in a recovery location identified by the error

### Requirement: Documentation builds respect checkout permissions

Documentation builds SHALL use configured temporary storage and the writable output destination without requiring write access to the checkout parent. Both first-time builds and replacement builds SHALL support a writable checkout beneath a read-only parent.

#### Scenario: The checkout parent is read-only

- **WHEN** the checkout and configured temporary storage are writable but the checkout parent is not
- **THEN** both editions build and complete output is installed without attempting to create a workspace in the checkout parent

### Requirement: Agent discovery groups public documentation

The documentation SHALL expose `llms.txt` with named, populated sections for Home / overview, Getting started, Usage, Examples, API reference, Operations, and Benchmarks. Its links SHALL use the deployed canonical documentation URL and resolve to generated Markdown. Selection SHALL include new public pages within existing sections automatically and exclude repository-only development material.

#### Scenario: An agent discovers public guidance

- **WHEN** an agent reads the documentation's `llms.txt`
- **THEN** it receives useful section headings and links to Markdown guidance under the deployed documentation URL

#### Scenario: A contributor adds a public page

- **WHEN** a contributor adds a page, including a nested page, within an existing selected public section and builds that corpus
- **THEN** the page appears in that section of `llms.txt` and has a generated Markdown equivalent without a separate export entry

#### Scenario: A build selects public content

- **WHEN** an agent reads generated indexes or exported documentation
- **THEN** repository-only development documents, OpenSpec artifacts, and raw library source trees are absent as exported pages

### Requirement: Markdown equivalents contain rendered documentation

Every page selected for agent discovery SHALL have a clean Markdown equivalent containing its rendered documentation content, including expanded snippets, code examples, and relevant links. Exports SHALL omit site navigation and theme controls while preserving meaningful headings, prose, code, tables, and links.

#### Scenario: A tool retrieves an example as Markdown

- **WHEN** a tool retrieves the selected example catalogue or an integration page's Markdown equivalent
- **THEN** it receives the expanded catalogue or complete included program rather than an unresolved snippet directive

#### Scenario: A tool retrieves reference or operations guidance

- **WHEN** a tool retrieves a selected reference, operations, or benchmark page as Markdown
- **THEN** its guidance, code, tables, and links remain readable without HTML navigation or theme controls

### Requirement: Combined documentation is available as text

The documentation SHALL expose `llms-full.txt` containing the selected rendered public documentation in section order when its measured size remains practical for this project. Generation SHALL be enabled by default; disabling it SHALL require recorded build measurements and a concrete size or usability reason. A combined document SHALL contain one edition's guidance without mixing stable and development content.

#### Scenario: A tool consumes the current combined corpus

- **WHEN** a documentation build produces a reasonably sized combined corpus
- **THEN** `llms-full.txt` exists and contains the selected pages' rendered content, including expanded examples

#### Scenario: Combined output becomes impractical

- **WHEN** measured combined output demonstrates a concrete size or usability problem
- **THEN** any decision to omit it records that evidence while retaining the sectioned index and per-page Markdown

### Requirement: HTML pages offer Copy as Markdown

Selected documentation pages SHALL expose a Copy as Markdown action that copies their generated Markdown equivalent. HTML content, navigation, search, appearance, and edition selection SHALL preserve their existing behavior apart from this added action.

#### Scenario: A reader copies rendered guidance

- **WHEN** a reader invokes Copy as Markdown on a selected example or guide page
- **THEN** the copied content is its generated Markdown, including any expanded snippets, and ordinary HTML reading remains usable

### Requirement: Agent exports respect documentation editions

Published stable and development editions SHALL each expose indexes, selected Markdown pages, and any enabled combined output for their own source corpus. Documentation-root `llms.txt` and any enabled `llms-full.txt` SHALL expose stable guidance. Generated index and document links SHALL remain within the corresponding edition except for intentional external references.

#### Scenario: An agent starts at the documentation root

- **WHEN** an agent retrieves root `llms.txt` or `llms-full.txt` from the assembled publication artifact
- **THEN** it receives stable guidance and Markdown links resolve within the stable edition

#### Scenario: An agent chooses development guidance

- **WHEN** an agent retrieves the development edition's index or combined document
- **THEN** it receives that edition's public content and links resolve within the development edition

#### Scenario: Stable sources predate agent exports

- **WHEN** a selected stable release lacks native export configuration
- **THEN** assembly fails visibly without borrowing development settings or replacing a previously complete artifact

### Requirement: Agent exports follow ordinary documentation builds

Ordinary local and publication documentation builds SHALL regenerate agent-facing files from the same canonical inputs as HTML, without a separate generation command or manual synchronization. Generated exports SHALL remain untracked in the source checkout. Existing strict validation and documentation CI SHALL remain effective.

#### Scenario: Canonical content changes

- **WHEN** a contributor changes a selected guide or included example and rebuilds that corpus using normal documentation tooling
- **THEN** HTML, per-page Markdown, indexes, and enabled combined output reflect that revision without editing generated files

#### Scenario: A clean build removes a public page

- **WHEN** a selected page is removed and the corpus is rebuilt using the normal clean build
- **THEN** its Markdown output and discovery entry disappear rather than remaining as stale documentation

#### Scenario: Publication assembles the output

- **WHEN** the existing documentation publication build succeeds
- **THEN** its complete artifact includes the native exports alongside HTML without requiring tracked generated files in the source checkout

### Requirement: Edition export policies follow source snapshots

Each documentation edition SHALL preserve its source snapshot’s export policy, including page selection, section names and order, description, and combined-output setting. A source lacking required export settings SHALL fail visibly rather than inherit another edition’s policy. Root discovery and combined exports SHALL follow the stable policy.

#### Scenario: Development changes a released export policy

- **WHEN** stable sources define an export policy and development changes section paths, description, order, or combined output
- **THEN** stable and root exports preserve the stable policy while development exports follow development’s policy

#### Scenario: A selected source lacks required exports

- **WHEN** a selected documentation snapshot has no native export configuration
- **THEN** assembly fails visibly without replacing a previously complete artifact

### Requirement: Repository provides Context7 configuration

The repository SHALL provide a root-level `context7.json` referencing the official Context7 schema and containing nonempty usage rules. The file SHALL conform to that schema, including rule length and count limits.

#### Scenario: Context7 reads repository configuration

- **WHEN** Context7 or a contributor reads the repository configuration
- **THEN** the file provides schema-valid usage rules

### Requirement: Context7 selects public documentation sources

Context7 configuration SHALL select the authored public guides and root README. Snippet-wrapper example pages, repository-only development guides, OpenSpec artifacts, submodule specifications, and root maintainer instructions SHALL be excluded from its configured documentation inputs. Complete integration programs SHALL remain available through the existing hosted documentation; this configuration need not include them in Context7.

#### Scenario: Context7 selects repository inputs

- **WHEN** the configuration's include and exclude settings are applied
- **THEN** `docs/user` and `README.md` are eligible while `docs/user/examples`, `docs/examples`, `docs/development`, `docs/specifications`, `openspec`, `AGENTS.md`, `CLAUDE.md`, and `CONTRIBUTING.md` are not

### Requirement: Context7 rules reflect implemented usage contracts

Context7 rules SHALL accurately summarize synchronous and asyncio imports, cached read boundaries and return types, freshness limits, manager lifecycle and isolation, coherence versus eviction, deployment prerequisites, and bypass behavior. Canonical public guides SHALL remain the detailed source of truth; rules SHALL NOT promise stronger consistency or broader support than the implementation.

#### Scenario: An agent follows cached-read guidance

- **WHEN** an agent uses the configured rules to choose clients, managers, cached reads, or raw operations
- **THEN** the guidance agrees with implemented public APIs and their canonical guides

#### Scenario: An agent chooses freshness-critical reads

- **WHEN** an agent evaluates read-after-write or current authorization requirements
- **THEN** the rules explain asynchronous invalidation and direct PyMongo reads with appropriate sessions and concerns

### Requirement: Context7 rules change with library behavior

Changes to behavior described by Context7 rules SHALL update affected rules in the same change as implementation and public guides. Contributor and agent instructions SHALL state this obligation. Review SHALL compare rule meaning with implemented behavior rather than treating JSON validity as proof of semantic synchronization.

#### Scenario: A cached-read return contract changes

- **WHEN** a change modifies the implemented return type or consumption contract for cached reads
- **THEN** affected Context7 rules and public guides are updated together before that change is completed

#### Scenario: An unrelated implementation changes

- **WHEN** a change leaves all usage contracts summarized by the rules intact
- **THEN** no mechanical rewrite of unchanged rules is required

### Requirement: Combined builds discover the published release

PR validation and publication SHALL use the same command to discover the latest published stable GitHub Release, fetch its exact tag, and select the tip of `docs/<tag>` on origin if present. Explicit local revisions SHALL support offline builds. Failed remote lookups or fetches SHALL abort assembly.

#### Scenario: A new stable release becomes available

- **WHEN** the next combined build starts after a stable release is published
- **THEN** its stable edition uses that release without a repository configuration update

#### Scenario: A contributor reproduces a specific release

- **WHEN** a contributor supplies an exact locally available release tag whose documentation sources use the current repository layout
- **THEN** assembly uses that tag without contacting GitHub to discover or fetch a release

#### Scenario: A tag uses a different documentation layout

- **WHEN** a contributor supplies a release tag that keeps its example sources outside the current layout
- **THEN** assembly exits unsuccessfully before installing a new artifact

#### Scenario: Release discovery or retrieval fails

- **WHEN** GitHub discovery or the remote ref lookup or retrieval of a selected source fails
- **THEN** the build exits unsuccessfully before installing a new artifact

### Requirement: Capacity guidance quantifies memory beyond the BSON budget

Public capacity guidance SHALL state that cache budgets bound stored and captured BSON, not process memory. It SHALL give measured examples of added process memory relative to stored BSON for large results, documents, small results, and large filters, and for concurrent partially consumed misses, naming the measured versions and conditions.

#### Scenario: An operator sizes a container memory limit

- **WHEN** an operator reads the capacity guidance for a workload with known result sizes and filter sizes
- **THEN** they can estimate the memory the cache adds beyond its configured budget and identify which workload shapes multiply it

### Requirement: Capacity guidance explains memory retained after release

Public capacity guidance SHALL explain that memory freed by eviction, cursor closure, or manager closure can remain part of the process and is reused rather than returned, so memory limits follow observed peaks. It SHALL distinguish container memory counters from process resident memory.

#### Scenario: Memory stays high after closing a manager

- **WHEN** an operator observes process memory above its pre-cache level after eviction, cursor closure, or manager closure
- **THEN** the guidance tells them whether to expect this, how it relates to the observed peak, and which counter their container limit applies to

### Requirement: Adoption guidance connects workload decisions to canonical contracts

Public documentation SHALL provide a concise adoption guide linking consistency, cache eligibility, supported environments, and deployment costs. It SHALL compare appropriate uses of indexed database reads, process-local caching, shared caches, HTTP caching, and edge caching without unsupported performance rankings.

#### Scenario: An application developer evaluates adoption

- **WHEN** a reader opens the adoption guide
- **THEN** they can identify freshness and process-model constraints and follow canonical references before choosing a caching layer

### Requirement: Eligibility guidance pairs operations with observable outcomes

Public guidance SHALL pair short operations with public counter observations for a miss, a hit, an oversized result, a session-bound read, unsupported cursor options, and a nondeterministic aggregation. It SHALL distinguish ordinary bypasses, oversized recordings, and direct reads.

#### Scenario: A reader investigates an uncached result

- **WHEN** a reader follows the eligibility exercise on a supported disposable deployment
- **THEN** they can distinguish each listed outcome using snapshot differences without private APIs

### Requirement: Permission recovery guidance states observable boundaries

Public operations guidance SHALL describe a disposable database change-stream permission-denial and restoration exercise using public stream-health and cache snapshots. It SHALL distinguish cache bypass from database availability and link canonical retry policy without promising fixed recovery times.

#### Scenario: Reads are permitted but watching the database is denied

- **WHEN** a reader follows the exercise
- **THEN** the guide identifies startup warnings, startup_failed health, stream_unavailable bypasses, and read-triggered recovery after permissions are restored

### Requirement: Upgrade guidance distinguishes reproducibility from compatibility

Public installation guidance SHALL recommend reproducible dependency selection and testing PyMongo upgrades before deployment, explain that driver integration can be sensitive to upgrades, and SHALL NOT claim that lockfiles or passing CI guarantee compatibility.

#### Scenario: An adopter updates PyMongo

- **WHEN** a reader follows the upgrade guidance
- **THEN** they retain reproducible versions and verify their application's cached reads, bypasses, lifecycle, and recovery before deploying the update

### Requirement: Python support badge follows published metadata

The README SHALL display a PyPI-backed supported-Python-versions badge with descriptive alternative text and a link to the installation guide. Its lowest displayed release line SHALL agree with the published package's minimum. Installation guidance SHALL state its edition's declared minimum; contributor guidance SHALL explain the distinction between installation eligibility, tested release lines, and the stable development pin.

#### Scenario: A release publishes the expanded support declaration

- **WHEN** a package release publishes the updated Python version classifiers
- **THEN** the badge displays Python 3.14 and 3.15 and the released installation guide states Python 3.14 or newer

#### Scenario: Development precedes package publication

- **WHEN** repository support declarations change without publishing a package
- **THEN** the badge continues to reflect PyPI metadata and the development installation guide describes the repository declaration

### Requirement: Quick start links local MongoDB setup

The README SHALL link local MongoDB setup before its executable example. The example SHALL use native PyMongo operations without custom connection-error handling.

#### Scenario: A reader prepares the quick start

- **WHEN** a reader reaches the README example
- **THEN** they can follow the single-member replica-set setup before running it

### Requirement: CI adopters can initialize disposable replica sets

The public guides SHALL provide replica-set setup fragments for existing GitLab Docker-executor and GitHub-hosted Ubuntu test jobs using digest-pinned MongoDB services and a shared PyMongo initializer. Initialization SHALL use explicit single-member configuration, bound readiness waits, succeed on repeated runs, and fail visibly on unavailable or unwritable servers. Tests SHALL begin only after a primary is writable.

#### Scenario: A fresh CI job starts

- **WHEN** an adopter follows either provider example
- **THEN** the initializer reaches a writable replica set and tests use the documented job-reachable connection string

#### Scenario: Initialization is repeated or cannot complete

- **WHEN** the initializer is repeated against the initialized service or the service is unavailable
- **THEN** it respectively succeeds without reinitialization or exits unsuccessfully within its deadline

### Requirement: Retention safeguard guidance states its bounds

The API reference SHALL document optional retention limits, validation, snapshot fields, count-enabled unique-key pair/fallback admission and separate decline counts without redefining bypasses. Deployment guidance SHALL give a configuration example, explain alias capacity and distinguish accounted key size from memory. It SHALL exclude in-flight requests, decoded results, opaque scalar referents and allocator retention from the guarantee and SHALL NOT promise an RSS ceiling.

#### Scenario: An operator configures the safeguard

- **WHEN** an operator follows the API reference and deployment guidance
- **THEN** they can enable each limit independently, interpret pair/fallback admission and decline counts separately from bypasses, and identify what remains outside the limits

#### Scenario: An operator chooses a small count limit

- **WHEN** they read the unique-key admission guidance
- **THEN** it explains a one-slot namespace fallback and a two-slot identity-plus-alias example, plus an occupied-cache example where an alias cannot displace an extra unrelated value
- **AND** it states that a key limit alone does not enable this policy

#### Scenario: An operator compares memory evidence

- **WHEN** they read current qualification results beside historical process-memory results
- **THEN** versions, configuration, occupancy and workload conditions identify which observations apply, without presenting historical measurements as current native-cache guarantees

### Requirement: README shows the achieved SLSA build level

While the newest published release has provenance, the README SHALL display the official SLSA badge for the Build level that release provenance achieves, with alternative text naming that level; otherwise it SHALL NOT display an SLSA badge. The badge SHALL link to the provenance verification guide in the default documentation edition. The displayed level SHALL change in the same change as any change to the achieved level.

#### Scenario: A reader evaluates supply-chain security

- **WHEN** a reader scans the README badges while the newest published release has provenance
- **THEN** they see an SLSA Build Level 2 badge, and following it opens the provenance verification section of the default documentation edition

### Requirement: Users can verify release provenance

The installation guide SHALL give a command to verify a downloaded distribution under the policy that publication enforces. It SHALL state what success proves and what it does not, and name the newest release without provenance. Other documents SHALL link to the guide instead of repeating it.

#### Scenario: A user verifies a downloaded wheel

- **WHEN** a user downloads a distribution of a release that has provenance and runs the documented command
- **THEN** verification succeeds, and the guide explains that this confirms which workflow, tag and commit produced the file, without proving that the code is free of defects

#### Scenario: A user verifies a release without provenance

- **WHEN** a user runs the documented command on a distribution of the named newest release without provenance, or of an earlier release
- **THEN** verification fails, and the guide has already told them that those releases have no provenance

#### Scenario: A reader starts from the security policy

- **WHEN** a reader opens the repository's security policy while the newest published release has provenance
- **THEN** it links to the provenance verification guide without repeating its commands

### Requirement: Measured performance claims state their magnitude

The canonical public explanation of an empirical effect on latency, CPU, memory, network, database load, or typical staleness SHALL state the measured size, its comparison baseline, and a link to the measurement record. Other pages MAY summarize the effect and link the canonical explanation; they SHALL include numbers only where the numbers materially improve the reader's understanding.

#### Scenario: A reader meets an overhead warning in a canonical guide

- **WHEN** a reader reads that a cache miss, change stream, or cached entry adds cost
- **THEN** the passage states the measured cost and its baseline, such as a direct read, and links the measurement

#### Scenario: A reader meets a short warning outside the canonical guide

- **WHEN** a quick start, example, or Context7 rule warns about staleness or cost
- **THEN** the warning links the canonical explanation instead of repeating its figures

#### Scenario: A reader meets added MongoDB server load

- **WHEN** a reader reads that caching adds MongoDB CPU or operations
- **THEN** the canonical explanation separates the added resource consumption, its measured effect on other operations on a busy server, and the conditions under which it can raise infrastructure cost, without assuming a hosting or billing model

### Requirement: Guarantees and limits come from implemented behavior

Public documentation SHALL state correctness guarantees, enforced bounds, and missing bounds from the implemented behavior, independently of measurements. It SHALL NOT omit or soften a risk because its magnitude or frequency cannot be measured.

#### Scenario: A reader evaluates read-after-write freshness

- **WHEN** a reader evaluates whether a cached read can be relied on after a write
- **THEN** the documentation states both the measured typical staleness and that no maximum staleness is guaranteed

### Requirement: Typical behavior is separated from worst observations and failure modes

Where an effect varies, public documentation SHALL distinguish the typical case, the best and worst observed cases with their conditions and frequency, and behavior under induced failures. It SHALL present failure-experiment results as observations of that failure, marking capped observations as censored rather than as maximum delays, and SHALL NOT present a worst case or failure mode as the normal behavior.

#### Scenario: A reader evaluates staleness risk

- **WHEN** a reader evaluates how stale cached reads can be
- **THEN** the documentation gives the measured typical window, the observed worst window and how often it occurred, and the behavior observed when a change stream stalls, each with its evidence

#### Scenario: A failure experiment reaches its deadline

- **WHEN** a failure experiment stops at its deadline while an operation is still in progress
- **THEN** the documentation reports a lower bound only for the effect that was still occurring at the deadline, such as stale hits or a blocked fallback read, and reports staleness from the last observed stale read rather than from the deadline

### Requirement: Cited measurements identify their scope and are repeated after material changes

Measurements cited by public documentation SHALL identify their revision, date, environment, and limitations. A cited measurement SHALL be repeated before it continues to be cited when a material change to the measured implementation path, a dependency, a default, or a measurement assumption can change its result.

#### Scenario: A release changes only unrelated code

- **WHEN** a release changes error messages, packaging, or an API that a cited measurement does not exercise
- **THEN** the measurement remains citable with its original revision and date

#### Scenario: A change affects a measured path

- **WHEN** a change can alter the result of a cited measurement
- **THEN** the measurement is repeated on a revision that includes the change before the documentation continues to cite it
