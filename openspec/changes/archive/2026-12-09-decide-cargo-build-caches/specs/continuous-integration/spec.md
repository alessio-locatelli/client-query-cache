# Spec Delta

## MODIFIED Requirements

### Requirement: CI preserves reusable validation caches

GitHub Actions SHALL restore and save a validation tool's reusable cache across compatible runs when its expected time saving outweighs its restore, save, and eviction costs. Contributor documentation SHALL state why CI does not persist the reusable state of a validation tool. Cache keys SHALL prevent reuse across incompatible toolchains or dependency sets while allowing later commits to reuse compatible entries. Validation results SHALL remain authoritative when a cache is absent or stale.

#### Scenario: A later pull request run checks unchanged inputs

- **WHEN** a validation job with a persisted cache runs with a compatible toolchain and dependency set after an earlier run saved that cache
- **THEN** the job restores that cache and saves updated reusable state for a subsequent run

#### Scenario: A validation cache is unavailable

- **WHEN** a compatible cache cannot be restored
- **THEN** the validation job still runs the full required checks and reports their actual results

#### Scenario: A reusable cache costs more than it saves

- **WHEN** restoring, saving, and storing a tool's reusable state are expected to cost more than the work it avoids
- **THEN** CI recreates that state in each job, and the contributor documentation states the reason
