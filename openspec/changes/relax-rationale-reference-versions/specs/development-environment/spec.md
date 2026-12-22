# Spec Delta

## MODIFIED Requirements

### Requirement: Rationale references remain valid across version updates

A rationale SHALL cite a documentation or source URL only when it helps a future developer understand the option or decision. Writing or editing a rationale SHALL check its claim against the version in use and cite published documentation through its stable or unversioned URL when one exists; other citations SHALL target the checked release through its documentation edition or a Git tag or commit SHA. A version update SHALL NOT require moving a citation.

#### Scenario: A pinned tool publishes versioned documentation

- **WHEN** a written or edited rationale cites documentation that the tool publishes both in release-specific editions and under a stable or latest alias
- **THEN** the URL targets that alias rather than a release-specific edition

#### Scenario: Only unversioned documentation exists

- **WHEN** a written or edited rationale cites a documentation site that has no release-specific editions
- **THEN** the rationale cites that site and states any checked version only as verification evidence

#### Scenario: Documentation exists only in release-specific editions

- **WHEN** a written or edited rationale cites documentation that the tool publishes only in release-specific editions
- **THEN** the URL targets the edition of the release against which the claim was checked

#### Scenario: A rationale cites source or repository-only documentation

- **WHEN** a written or edited rationale cites source code, or documentation that exists only as files in the tool's repository
- **THEN** the URL targets a Git tag or commit SHA of the release against which the claim was checked

#### Scenario: Stable documentation describes another release

- **WHEN** a rationale's stable documentation citation no longer supports its claim for the repository-selected release
- **THEN** the rationale cites documentation or source at a Git tag or commit SHA of the selected release

#### Scenario: A version update leaves the rationale unchanged

- **WHEN** a dependency update changes a tool's selected version without editing a rationale that cites the tool
- **THEN** the update moves none of the rationale's citations, and pinned citations, including release-specific documentation editions, remain evidence for the release they name

#### Scenario: The repository selects no version

- **WHEN** a cited tool has no repository-selected version
- **THEN** its version in use is the release against which the claim was checked

#### Scenario: A link adds no context

- **WHEN** a URL neither explains the option nor supports the stated default or rationale
- **THEN** the rationale omits it

## RENAMED Requirements

- FROM: `### Requirement: Rationale references target the version in use`
- TO: `### Requirement: Rationale references remain valid across version updates`
