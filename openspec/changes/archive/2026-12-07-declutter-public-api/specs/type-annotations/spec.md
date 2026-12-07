# Spec Delta

## MODIFIED Requirements

### Requirement: Public numeric interfaces state their ranges

Public numeric configuration fields and parameters whose range the library validates SHALL carry annotations that state that range. Public snapshot fields SHALL carry annotations stating the range they keep whenever the cache core's internal recording parameters keep their annotated ranges, and those parameters SHALL carry their ranges.

#### Scenario: A user inspects a cache budget field

- **WHEN** a user or tool reads the annotation of a public cache budget or stream await-time setting
- **THEN** the annotation states the range that construction enforces

#### Scenario: A user inspects a snapshot counter

- **WHEN** a user or tool reads the annotation of a public snapshot hit, miss, or byte counter
- **THEN** the annotation states that the counter is non-negative

#### Scenario: A caller records logical event bytes directly

- **WHEN** a reader inspects the annotation of the internal method that records a logical event byte count
- **THEN** the annotation states that the count is non-negative, the range the snapshot total relies on
