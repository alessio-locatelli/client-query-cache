# Spec Delta

## MODIFIED Requirements

### Requirement: Telemetry requires construction-time opt-in

`CacheConfig` and `SharedCacheConfig` SHALL expose `enable_telemetry=False`. Only exact built-in booleans SHALL be accepted, otherwise raising `CacheConfigurationError`. The setting SHALL remain fixed for each core or shared server lifetime. Both execution models and all storage implementations SHALL honor it.

#### Scenario: Default construction

- **WHEN** an application constructs a process-local core or shared server without enabling telemetry
- **THEN** optional diagnostic collection is disabled

#### Scenario: Explicit enablement

- **WHEN** an application supplies `enable_telemetry=True`
- **THEN** collection starts at construction and preserves the enabled observation contracts

#### Scenario: Invalid setting

- **WHEN** a caller supplies `1`, `None`, a string, or another non-boolean value
- **THEN** configuration construction raises `CacheConfigurationError` naming `enable_telemetry`

### Requirement: Diagnostic access rejects disabled collection

When telemetry is disabled, cache snapshots, stream-health snapshots, stream-cost snapshots, active stream-cost database discovery, owner snapshots, and metrics registration SHALL raise `CacheConfigurationError` directing callers to `enable_telemetry=True`. Rejection SHALL occur locally before diagnostic I/O or report construction. Disabled inspection SHALL NOT fabricate zero values or silently enable collection.

#### Scenario: Disabled diagnostics are called

- **WHEN** an application invokes any listed diagnostic interface on a disabled source, including after close
- **THEN** it receives the actionable configuration error without a report, owner request or collection activation

#### Scenario: Enabled diagnostics after close

- **WHEN** an application inspects an enabled source after close
- **THEN** existing post-close result and error contracts remain applicable
