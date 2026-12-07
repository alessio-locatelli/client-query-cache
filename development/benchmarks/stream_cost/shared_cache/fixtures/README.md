# Shared-cache protocol fixtures

These inputs exercise calibration, scheduling, report validation and timed fault recovery. `v5` registers the direct, independent and shared-index paths, and `v6` declares fault applicability and recovery timing. `v4` remains only as the frozen input of historical socket-owner reports; the harness rejects it because the socket-owner path no longer exists. Version numbers name protocols, not supported library releases.

The harness owner measures invalidation lag, stream health and recovery windows itself. Its change streams request the event timestamps that telemetry-enabled process-local workers also request, so owner stream bytes are comparable with those workers' but exceed a production owner's, which requests no timestamps.

For a fresh comparison, register the workload and environment explicitly; frozen
rates are host-specific. The [concurrent-worker protocol](../../../../../docs/development/reports/concurrent-worker-workload/v1/registration.md)
provides a sustained read/write workload. Historical studies link their immutable
inputs and source revisions from their reports.
