# Shared-cache protocol fixtures

These inputs exercise calibration, scheduling, report validation and timed fault recovery. `v5` registers the direct, independent and shared-index paths, and `v6` declares fault applicability and recovery timing. `v4` remains only as the frozen input of historical socket-owner reports; the harness rejects it because the socket-owner path no longer exists. Version numbers name protocols, not supported library releases.

For a fresh comparison, register the workload and environment explicitly; frozen
rates are host-specific. The [concurrent-worker protocol](../../../../../docs/development/reports/concurrent-worker-workload/v1/registration.md)
provides a sustained read/write workload. Historical studies link their immutable
inputs and source revisions from their reports.
