# Spec Delta

## ADDED Requirements

### Requirement: Owner streams apply the poll deadline

The owner's change streams SHALL apply the process-local poll deadline and stalled-poll handling with the owner's await time. Progress expiry SHALL remain in place alongside them and keep disabling hits within three seconds of the owner's last successful poll.

#### Scenario: The owner's stream stalls

- **WHEN** the owner's poll for a database misses its deadline while the owner keeps running
- **THEN** workers' mapped lookups and owner requests stop returning hits for that database, captures taken before the stall cannot be admitted, and no entry cached before the stall is served after the owner's new stream opens

#### Scenario: The owner cannot run

- **WHEN** the owner process is suspended
- **THEN** workers stop serving hits within three seconds of its last successful poll
