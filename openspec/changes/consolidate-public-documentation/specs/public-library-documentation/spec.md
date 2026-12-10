# Public library documentation delta

## MODIFIED Requirements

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

### Requirement: Caching prerequisites are explicit

The canonical installation guidance SHALL state that caching requires MongoDB 8.0+ on a replica set or sharded cluster, with database change-stream access. It SHALL explain that standalone servers and older MongoDB versions perform uncached reads through PyMongo. It SHALL NOT describe this as varying caching “effectiveness” or merely restate PyMongo deployment support.

#### Scenario: A reader checks a local standalone server

- **WHEN** a reader starts at the README or installation requirements to check a standalone MongoDB server
- **THEN** they learn that its reads bypass the cache, can follow the requirements explanation, and can identify how to enable caching locally

## ADDED Requirements

### Requirement: Public compatibility versions have one authored source

Each exact compatibility version SHALL have one authored public source per edition. README, other public guides, and Context7 SHALL direct readers to the applicable source when the exact version matters. Edition-local links SHALL stay within that edition. The README SHALL identify its quick start as targeting the published package and direct readers installing from `main` to the development requirements.

#### Scenario: A support minimum changes

- **WHEN** a compatibility minimum changes for a documentation edition
- **THEN** the new minimum requires one public documentation edit for that edition and is reachable from every entry point that directs readers to it

#### Scenario: The released package and main have different requirements

- **WHEN** readers use the README to install the published package or build from `main`
- **THEN** they can distinguish the two paths and find the requirements for the version they are installing

### Requirement: Public Markdown renders correctly on GitHub and the site

Markdown shared by GitHub and the published site SHALL display its intended structure and visible text in both renderers. Contributor guidance SHALL record verified rendering pitfalls and portable forms and SHALL describe how to inspect affected output in both renderers.

#### Scenario: An API type contains a literal pipe

- **WHEN** the API reference renders the optional string type on GitHub and on the published site
- **THEN** both render the code as `str | None` with the pipe intact and no visible escape character

### Requirement: Material support limitations have a documented reason

Significant compatibility exclusions and non-obvious behavioral limitations SHALL have a brief, evidence-backed reason when it helps readers evaluate, configure, or use the library. The guide SHALL state the reason or link to a canonical explanation or a relevant open or closed GitHub issue. If evidence for a needed reason is missing, contributors SHALL ask the maintainer how to proceed.

#### Scenario: A reader checks a support exclusion

- **WHEN** a reader encounters a significant compatibility exclusion or a non-obvious limitation that affects a practical decision
- **THEN** they can find the specific reason or decision record from that claim, with the scope of any tracked support work accurately represented

#### Scenario: A reader looks up accepted values

- **WHEN** a routine API constraint has no rationale that would inform a reader's decision
- **THEN** the documented accepted values and resulting behavior are sufficient
