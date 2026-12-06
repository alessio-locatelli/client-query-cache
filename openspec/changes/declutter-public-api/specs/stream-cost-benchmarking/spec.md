# Spec Delta

## ADDED Requirements

### Requirement: Benchmark lag capture uses contiguous event-count windows

The benchmark harness SHALL capture bounded, gap-free event-count windows of applied-invalidation lag samples from the manager under test, without runtime configuration or hooks in the library.

#### Scenario: Lag telemetry does not grow without bound

- **WHEN** a database-scoped stream processes a sustained high volume of events over a long-lived run
- **THEN** the retained invalidation-lag distribution stays within its pre-registered bounded size instead of retaining one sample per event indefinitely

#### Scenario: A capture window is defined by duration instead of a fixed event count

- **WHEN** a capture window is bounded by wall-clock duration rather than a fixed, pre-registered number of contiguous filtered events
- **THEN** the configuration is rejected, since a duration-bounded window has an unbounded, workload-dependent event count and cannot support uniform block-bootstrap selection or a fixed memory bound

#### Scenario: An uncached-collection event is treated as part of window contents

- **WHEN** an event the router inspects and discards for an uncached collection is counted toward a capture window's event total or its separation from adjacent windows
- **THEN** the configuration is rejected, since that event has no invalidation timestamp and is not part of this distribution; windows are defined over the filtered sequence of invalidation-producing events only

#### Scenario: A histogram is used instead of captured windows

- **WHEN** the harness retains this distribution in a fixed-bucket histogram rather than complete captures of pre-registered windows
- **THEN** the configuration is rejected, since a histogram cannot support the block-bootstrap confidence-interval computation this distribution's percentile comparisons require

#### Scenario: Captured events have internal gaps

- **WHEN** a capture window's retained events are missing events from the filtered invalidation-event sequence that actually fell within that window's span
- **THEN** the configuration is rejected, since a window with internal gaps is not a genuinely contiguous block and cannot serve as a valid block-bootstrap block

### Requirement: Benchmark lag capture plans are registered before sampling

The capture plan SHALL fix window count, event count, and separation before a benchmark run.

#### Scenario: The capture plan cannot resolve the compared percentile

- **WHEN** the total event count captured across the configured windows is below the minimum sample count the configured percentile requires, or below what its confidence-interval computation requires at the pre-registered confidence level
- **THEN** the benchmark's capture plan is rejected as insufficient for the percentile it is required to support

#### Scenario: A capture plan is chosen after seeing results

- **WHEN** a report's window count, fixed events per window, or window separation is not part of the pre-run configuration fixed before sampling
- **THEN** report validation rejects the confidence interval as not pre-registered

#### Scenario: A report claims the capture plan handles arbitrary dependence

- **WHEN** a report presents the pre-registered window size, count, and separation as proven sufficient for any event-dependence pattern
- **THEN** it is rejected unless it discloses that the plan reflects the best available burst-duration assumption for the measured workload and cannot prove sufficiency for arbitrary dependence

### Requirement: Benchmark lag windows support uniform block resampling

Benchmark confidence intervals SHALL resample complete equal-sized capture windows uniformly.

#### Scenario: An order-statistic interval is used instead of a block bootstrap

- **WHEN** a report computes a percentile confidence interval using the plain order-statistic method, treating the retained lag samples as independent
- **THEN** report validation rejects the interval, since dependence between consecutive routed events (bursty or queued writes) can take forms — nonlinear, phase-locked — that this method assumes away

#### Scenario: Windows are resampled by weighted size instead of uniformly

- **WHEN** a block bootstrap draws capture windows with probability weighted by their event count, rather than uniformly among the equal-sized windows
- **THEN** the resampling is rejected, since equal-sized windows require uniform selection — size-weighted selection of a block whose full content is also included double-counts large blocks quadratically
