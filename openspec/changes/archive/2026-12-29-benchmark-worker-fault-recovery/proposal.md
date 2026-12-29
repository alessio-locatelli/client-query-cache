# Proposal

## Why

Single-manager stress tests cannot show whether every worker in a process group
serves current data after a fault. A healthy worker can mask a stale cache in
another worker when an application balances requests across them.

## What Changes

Exercise the direct and independent-cache paths in container-backed integration
tests. See [the design](design.md) for the fault controls and the decision to
end the timing study.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `multi-worker-benchmarking`

## Impact

- Code and tests: `development/benchmarks/stream_cost/topology.py` and
  `tests/benchmark/stream_cost/`.
