# stream-cost-observability Specification

## Purpose

This capability exposes safe, precisely labelled cache and stream measurements that can inform workload-specific benchmark analysis without exposing application data.

## Requirements

### Requirement: Snapshots expose scoped cache and stream measurements

With telemetry enabled, manager snapshots SHALL expose immutable cache and stream-cost measurements with explicit scope.

#### Scenario: An application exports measurements

- **GIVEN** telemetry is enabled
- **WHEN** an application serializes a manager measurement snapshot
- **THEN** the output contains only observations, no explanatory text, and no cached document or credential value

### Requirement: Oversized bypasses have a distinct count

Snapshots SHALL distinguish oversized-result bypasses from other cache bypasses.

#### Scenario: An oversized result is distinguishable from other bypasses

- **WHEN** the manager rejects a result because its encoded size exceeds the configured max-entry size
- **THEN** the oversized-bypass counter increments and no other bypass-reason counter does

### Requirement: Snapshots measure invalidation delivery lag

With telemetry enabled, the manager SHALL measure event wall-time to applied-invalidation lag per database stream.

#### Scenario: Heavy unrelated write traffic delays invalidation

- **GIVEN** telemetry is enabled
- **WHEN** a database-scoped stream is processing a high volume of writes to collections it is not caching
- **THEN** the reported invalidation-lag percentiles for that stream reflect any resulting delay in delivering invalidations to the cached collections sharing it

#### Scenario: Lag is computed from a comparable clock

- **GIVEN** telemetry is enabled
- **WHEN** the manager computes invalidation delivery lag for a routed event
- **THEN** it subtracts the event's projected `wallTime` from the local time it applied the invalidation, never the event's `clusterTime`, and the lag metrics state its clock-skew limitation

### Requirement: Raw lag states its clock and topology limits

Raw invalidation lag SHALL be labeled with its clock-offset limitation and supported topology.

#### Scenario: The lag measurement is applied to a sharded topology

- **WHEN** a report applies this invalidation-lag measurement or its single-server calibration to a sharded-cluster benchmark topology
- **THEN** report validation rejects it, since events from different shards originate from different clocks that one offset cannot represent

#### Scenario: A calibrated value is presented under the raw label

- **WHEN** a report presents a clock-offset-corrected lag value under the raw lag's "unmeasured offset" limitation, instead of a separate field labelled with the calibration's residual uncertainty
- **THEN** report validation rejects the presentation as conflating an uncorrected measurement with a corrected one

#### Scenario: A negative raw sample is clamped or discarded

- **WHEN** the server's clock reads ahead of the benchmark host and a routed event's raw `A − W` value is negative
- **THEN** the bounded structure retains that negative value rather than clamping it to zero or discarding it

### Requirement: Stream projection preserves coherency fields

Benchmark instrumentation SHALL observe the same projected event fields required for invalidation and resume. It SHALL not request full-document update lookup solely for invalidation measurement.

#### Scenario: A projected update is processed

- **WHEN** the manager receives an update event during a measured run
- **THEN** it can route invalidation and preserve its resume token without a full document payload

### Requirement: Stream-poll counts describe worker calls

The existing `stream_polls` counter SHALL be labelled as the number of manager calls into change-stream iteration, not the number of MongoDB `getMore` commands. Documentation and benchmark reports SHALL NOT use it as a wire-command count. An await-time comparison SHALL obtain actual `getMore` counts from command-level observation and keep them separately labelled from the manager counter.

#### Scenario: One iteration call issues multiple commands

- **WHEN** the manager makes one change-stream iteration call and the driver issues multiple `getMore` commands before returning an event
- **THEN** `stream_polls` records the one manager call while command-level observation records each `getMore`

### Requirement: Stream recovery preserves cumulative stream counters

When stream recovery clears a database's cached namespaces, the manager SHALL discard that database's retained lag samples and SHALL NOT reset its cumulative stream polls, logical event bytes, or invalidations.

#### Scenario: A stream recovers after an error

- **GIVEN** telemetry is enabled
- **WHEN** a database's stream recovers and its cached namespaces are cleared
- **THEN** its stream-cost counters keep increasing from their previous values, and its lag percentiles reflect only samples recorded after recovery

### Requirement: Lag samples are retained in a bounded rolling buffer

With telemetry enabled, the manager SHALL retain, per database, the 1,000 most recent applied-invalidation lag samples in a rolling buffer, including negative raw samples, and make each sample available to the lag percentile gauges as soon as it is recorded. Applications SHALL NOT configure the buffer.

#### Scenario: Lag telemetry does not grow without bound

- **GIVEN** telemetry is enabled
- **WHEN** a database-scoped stream processes a sustained high volume of events over a long-lived run
- **THEN** the retained samples stay at the most recent 1,000 instead of one sample per event indefinitely

#### Scenario: Writes are infrequent

- **GIVEN** telemetry is enabled
- **WHEN** a database has recorded only a few invalidations
- **THEN** the lag percentile gauges already reflect those samples
