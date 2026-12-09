# Spec Delta

## MODIFIED Requirements

### Requirement: CI preserves reusable validation caches

GitHub Actions SHALL restore and save a validation tool's reusable cache across compatible runs when measurements show a net benefit after restore, save, and eviction costs. Contributor documentation SHALL record each rejected cache with its measurements. Cache keys SHALL prevent reuse across incompatible toolchains or dependency sets while allowing later commits to reuse compatible entries. Validation results SHALL remain authoritative when a cache is absent or stale.

#### Scenario: A later pull request run checks unchanged inputs

- **WHEN** a validation job with a persisted cache runs with a compatible toolchain and dependency set after an earlier run saved that cache
- **THEN** the job restores that cache and saves updated reusable state for a subsequent run

#### Scenario: A validation cache is unavailable

- **WHEN** a compatible cache cannot be restored
- **THEN** the validation job still runs the full required checks and reports their actual results

#### Scenario: A reusable cache costs more than it saves

- **WHEN** measurements show that restoring, saving, and storing a tool's reusable state cost more than the work it avoids
- **THEN** CI recreates that state in each job, and the contributor documentation records the measurements and the conditions for revisiting the decision
