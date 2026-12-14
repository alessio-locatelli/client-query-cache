# Stream-cost decision evidence

For current workload costs, see the [December 2026 stream-cost matrix](../../documentation-evidence/2026-12/summary.md#stream-cost-matrix).

## Consolidated stream decision

At `a2106ef`, three control/loaded pairs tested one database stream routing two
relevant collections while unrelated writes ran. Each side scheduled forty
relevant writes at 100 ms intervals and captured four ten-event lag windows.
The [decision input](decision-pre-registration.json) specifies clock uncertainty,
resampling and thresholds. All pairs met the 500 ms absolute lag and 100 ms
added-lag criteria, supporting keeping serial database routing for that workload.
Python 3.14.6/PyMongo 4.18.1/MongoDB 8.0.4 and one CPU/1 GiB were recorded.
Lag includes server and transport time; undetected clock steps between calibration
samples remain a limitation. This is not a throughput or cross-host guarantee.

## Reproduce

For the historical measurements, check out the named source and use its locked
contributor environment. For fresh current-code measurements:

```bash
uv run -- python -m development.benchmarks.stream_cost.run --direct-path-proxy --output-dir /tmp/agents/stream-cost
uv run -- python -m development.benchmarks.stream_cost.decision_evidence --output /tmp/agents/stream-decision.json
```

Choose a new output path each time and keep raw results untracked. Current
workload/report definitions are maintained in the
[developer protocol](../../../stream-cost-benchmarks.md).
