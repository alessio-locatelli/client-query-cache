# Spec Delta

## ADDED Requirements

### Requirement: Package metadata declares production-stable status

The published package metadata SHALL declare the `Development Status :: 5 - Production/Stable` trove classifier and no other development-status classifier.

#### Scenario: A user inspects the package on PyPI

- **WHEN** a user views the classifiers of a published release from `1.0.0` onward
- **THEN** the development status is Production/Stable

### Requirement: Major-version release notes state migration impact

The changelog section of each new major version SHALL state whether code that uses only the public API of the previous version needs changes, and SHALL list every required migration step under its breaking changes. It SHALL link to the compatibility policy.

#### Scenario: A user upgrades to a new major version

- **WHEN** a user reads the changelog section of a new major version
- **THEN** it states whether migration is needed, lists each required step, and links to the compatibility policy

#### Scenario: A major version has no incompatible public changes

- **WHEN** upgrading to a new major version requires no change to code that uses the previous version's exported names
- **THEN** its changelog section states that no migration is needed
