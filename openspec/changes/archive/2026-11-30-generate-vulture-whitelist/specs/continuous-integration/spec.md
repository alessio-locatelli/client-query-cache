## ADDED Requirements

### Requirement: Pull requests validate changes to the Vulture whitelist

Pull request validation SHALL check the generated Vulture whitelist when it differs between the pull request base and the tree under validation. The ordinary dead-code check SHALL run independently of this condition.

#### Scenario: A pull request changes the whitelist

- **WHEN** a pull request changes, removes, or renames the tracked whitelist
- **THEN** the quality gate fails if the canonical file is missing, regeneration fails, or regeneration produces different content

#### Scenario: A pull request leaves the whitelist unchanged

- **WHEN** a pull request makes other changes and leaves the whitelist unchanged
- **THEN** the quality gate skips the generated-content comparison
