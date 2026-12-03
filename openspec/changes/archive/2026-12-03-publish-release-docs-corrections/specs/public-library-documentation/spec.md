## MODIFIED Requirements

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
