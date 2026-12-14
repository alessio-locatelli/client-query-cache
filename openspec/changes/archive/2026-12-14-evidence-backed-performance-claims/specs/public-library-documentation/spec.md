# Spec Delta

## ADDED Requirements

### Requirement: Measured performance claims state their magnitude

The canonical public explanation of an empirical effect on latency, CPU, memory, network, database load, or typical staleness SHALL state the measured size, its comparison baseline, and a link to the measurement record. Other pages MAY summarize the effect and link the canonical explanation; they SHALL include numbers only where the numbers materially improve the reader's understanding.

#### Scenario: A reader meets an overhead warning in a canonical guide

- **WHEN** a reader reads that a cache miss, change stream, or cached entry adds cost
- **THEN** the passage states the measured cost and its baseline, such as a direct read, and links the measurement

#### Scenario: A reader meets a short warning outside the canonical guide

- **WHEN** a quick start, example, or Context7 rule warns about staleness or cost
- **THEN** the warning links the canonical explanation instead of repeating its figures

#### Scenario: A reader meets added MongoDB server load

- **WHEN** a reader reads that caching adds MongoDB CPU or operations
- **THEN** the canonical explanation separates the added resource consumption, its measured effect on other operations on a busy server, and the conditions under which it can raise infrastructure cost, without assuming a hosting or billing model

### Requirement: Guarantees and limits come from implemented behavior

Public documentation SHALL state correctness guarantees, enforced bounds, and missing bounds from the implemented behavior, independently of measurements. It SHALL NOT omit or soften a risk because its magnitude or frequency cannot be measured.

#### Scenario: A reader evaluates read-after-write freshness

- **WHEN** a reader evaluates whether a cached read can be relied on after a write
- **THEN** the documentation states both the measured typical staleness and that no maximum staleness is guaranteed

### Requirement: Typical behavior is separated from worst observations and failure modes

Where an effect varies, public documentation SHALL distinguish the typical case, the best and worst observed cases with their conditions and frequency, and behavior under induced failures. It SHALL present failure-experiment results as observations of that failure, marking capped observations as censored rather than as maximum delays, and SHALL NOT present a worst case or failure mode as the normal behavior.

#### Scenario: A reader evaluates staleness risk

- **WHEN** a reader evaluates how stale cached reads can be
- **THEN** the documentation gives the measured typical window, the observed worst window and how often it occurred, and the behavior observed when a change stream stalls, each with its evidence

#### Scenario: A failure experiment reaches its deadline

- **WHEN** a failure experiment stops at its deadline while an operation is still in progress
- **THEN** the documentation reports a lower bound only for the effect that was still occurring at the deadline, such as stale hits or a blocked fallback read, and reports staleness from the last observed stale read rather than from the deadline

### Requirement: Cited measurements identify their scope and are repeated after material changes

Measurements cited by public documentation SHALL identify their revision, date, environment, and limitations. A cited measurement SHALL be repeated before it continues to be cited when a material change to the measured implementation path, a dependency, a default, or a measurement assumption can change its result.

#### Scenario: A release changes only unrelated code

- **WHEN** a release changes error messages, packaging, or an API that a cited measurement does not exercise
- **THEN** the measurement remains citable with its original revision and date

#### Scenario: A change affects a measured path

- **WHEN** a change can alter the result of a cited measurement
- **THEN** the measurement is repeated on a revision that includes the change before the documentation continues to cite it
