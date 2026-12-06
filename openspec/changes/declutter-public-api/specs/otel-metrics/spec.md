# Spec Delta

## ADDED Requirements

### Requirement: Metrics registration accepts managers only

The optional metrics bridge SHALL accept a process-local or shared manager of either execution model, passed as its `manager` parameter, and no other statistics source. Registration and collection SHALL remain local and read-only, and SHALL preserve existing instrument names, attributes, optional dependency behavior, and caller ownership of telemetry configuration.

#### Scenario: An application registers a manager

- **WHEN** an application supplies a synchronous or asyncio manager and its own meter
- **THEN** the bridge exposes the manager's cache and stream measurements without creating a telemetry provider or performing database I/O

#### Scenario: An application passes a manager by keyword

- **WHEN** an application calls `register_cache_metrics(meter, manager=manager)`
- **THEN** registration succeeds with the same instrument identities as a positional call

### Requirement: Stream-cost observations follow the manager's active databases

At each collection cycle, the adapter SHALL discover the manager's databases with stream-cost telemetry and label per-database observations with `db.namespace`.

#### Scenario: A new database begins reporting stream-cost telemetry

- **WHEN** a database that previously had no stream-cost telemetry begins having its change stream tracked
- **THEN** subsequent collection cycles include that database's observations, each carrying its database name under the `db.namespace` attribute, without any reconfiguration of the adapter

### Requirement: Invalidation-delivery lag is exposed as percentile gauges over retained samples

The adapter SHALL expose the invalidation-delivery-lag distribution as one or more `ObservableGauge` instruments computed, at each collection cycle, from the manager's currently retained lag samples for each database — never as a synchronous per-event `Histogram`, since OpenTelemetry defines no observable or asynchronous Histogram instrument.

#### Scenario: A percentile gauge is computed from retained samples

- **WHEN** a metrics collection cycle runs while a database has retained invalidation-lag samples
- **THEN** the adapter computes the configured percentile(s) from the currently retained samples and reports them as gauge values

## MODIFIED Requirements

### Requirement: Point-in-time cache state is exposed as observable gauges

The adapter SHALL register an OpenTelemetry `ObservableGauge` for entry count, described as the records that occupy `max_entries` capacity including unique-key aliases, and one for the manager's shared resident-byte usage. Each gauge's reported value SHALL equal the corresponding snapshot field's current value at collection time, and SHALL NOT be treated as a monotonic or cumulative quantity.

#### Scenario: Resident bytes decreases between collection cycles

- **WHEN** cache evictions or a namespace clear reduce the manager's resident bytes between two metrics collection cycles
- **THEN** the reported gauge value decreases accordingly, without the adapter or the underlying instrument rejecting or clamping the decrease

### Requirement: Percentile gauges carry the clock-skew limitation

Each reported percentile gauge's description SHALL state the clock-skew limitation of the underlying raw lag measurement, so a consumer of the metric sees that caveat.

#### Scenario: A percentile gauge's description states the clock-skew limitation

- **WHEN** a metrics collection cycle reports a percentile gauge value
- **THEN** its description states that the lag compares the MongoDB server's clock with the application host's clock

### Requirement: Metrics collection never mutates cache or stream-cost state

Registering or invoking the adapter's instrument callbacks SHALL be read-only with respect to the manager's cache and stream-cost statistics: it SHALL NOT reset, clear, or otherwise alter any counter, gauge source, or retained lag sample it reads.

#### Scenario: Repeated metrics collection does not reset counters

- **WHEN** an OpenTelemetry metrics collection cycle runs any number of times
- **THEN** the manager's `snapshot()` and `stream_cost_snapshot()` results and its retained lag samples are unaffected by that collection

## REMOVED Requirements

### Requirement: Stream-cost observations discover active databases

**Reason**: Stream recovery no longer resets cumulative stream counters, so the reset scenario has no subject; "Stream-cost observations follow the manager's active databases" replaces this requirement.

**Migration**: None.

### Requirement: Invalidation-delivery lag is exposed as derived percentile gauges

**Reason**: Lag is retained as rolling samples rather than capture windows; "Invalidation-delivery lag is exposed as percentile gauges over retained samples" replaces this requirement.

**Migration**: None.

### Requirement: Metrics registration accepts manager inspection

**Reason**: The cache core is no longer public, so the bridge stops accepting it and its `cache_core` parameter name; "Metrics registration accepts managers only" replaces this requirement.

**Migration**: Pass the manager: `register_cache_metrics(meter, manager)`.
