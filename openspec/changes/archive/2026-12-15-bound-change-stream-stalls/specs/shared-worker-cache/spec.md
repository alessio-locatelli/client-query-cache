# Spec Delta

## ADDED Requirements

### Requirement: Owner streams apply the poll deadline

The owner's change streams SHALL apply the process-local poll deadline and stalled-poll handling with the owner's await time. Progress expiry SHALL independently disable hits within three seconds of the owner's last successful poll. When a poll succeeds after progress has expired, the owner SHALL clear that database's cached data before hits resume.

#### Scenario: The owner's stream stalls

- **WHEN** the owner's poll for a database misses its deadline while the owner keeps running
- **THEN** workers' mapped lookups and owner requests stop returning hits for that database, captures taken before the stall cannot be admitted, collection-metadata probes started before the stall cannot register their namespace, and no entry cached before the stall is served after the owner's new stream opens

#### Scenario: The owner cannot run

- **WHEN** the owner process is suspended
- **THEN** workers stop serving hits within three seconds of its last successful poll
- **AND** once the owner polls successfully again, neither mapped lookups nor owner requests serve an entry cached before the expiry, and captures taken before the expiry cannot be admitted
