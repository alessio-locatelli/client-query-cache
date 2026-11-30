## ADDED Requirements

### Requirement: Contributors regenerate the Vulture whitelist programmatically

The repository SHALL provide a documented command that regenerates `development/.vulture_whitelist` using the same Vulture release and analysis scope as dead-code validation, with the whitelist itself omitted from the analysis. Contributors SHALL review new suppressions and resolve genuine dead code before accepting the generated diff.

#### Scenario: A contributor regenerates a whitelist

- **WHEN** Vulture completes analysis with or without candidates
- **THEN** the command writes the complete generated output, including an empty file when there are no candidates
- **AND** a second run against the same inputs produces identical content

#### Scenario: Vulture cannot complete analysis

- **WHEN** generation fails or the analyzer reports an error alongside candidates
- **THEN** the command reports the cause and preserves the existing whitelist

#### Scenario: A contributor checks a whitelist

- **WHEN** the contributor runs the documented check command
- **THEN** it succeeds only if the whitelist matches regenerated output
- **AND** a mismatch or missing file reports how to regenerate it without changing any files
