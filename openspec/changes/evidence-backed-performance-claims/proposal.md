# Proposal

## Why

Public guides warn about staleness, miss overhead, stream cost, MongoDB CPU, and memory without saying how large or how common these effects are. Readers take "no guaranteed maximum delay" or "a miss costs more than a direct read" as the normal case, although the measured typical invalidation lag is a few milliseconds and a miss adds tens to about a hundred microseconds. A reported MongoDB CPU increase does not say whether it slows other queries or costs money. Several cited numbers come from code that has changed materially since (0.1.0 stream costs, 0.8.0 shared-cache windows, an October 2026 concurrent-worker run), and some cases were never measured: staleness over a real network, behavior when a change stream stalls silently, and contention on a busy server.

## What Changes

- Add a contributor writing guideline that applies the requirements in `specs/public-library-documentation/spec.md` to every public documentation edit.
- Re-measure the cited numbers whose measured code paths changed, on the current revision, on one host and in one campaign, and record the results as a tracked report.
- Measure the missing cases: application-observed staleness against a local and a hosted deployment, a silent-stall recovery experiment for both managers, and MongoDB CPU contention with other operations.
- Rewrite the affected claims in `README.md`, `docs/user/`, and `context7.json`, keeping every correctness warning, and correct any claim that the new measurements contradict.
- Regenerate the README and benchmark latency chart from the new measurements.

[PR #624](https://github.com/alessio-locatelli/client-query-cache/pull/624) (FAQ) depends on this change and adopts its wording after it merges.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `public-library-documentation`: adds requirements for quantified performance claims, guarantees stated from implemented behavior, separation of typical behavior from worst observations and failure modes, and refreshing cited measurements after material changes.

## Impact

- Documentation: `CONTRIBUTING.md` (writing guidelines), `README.md`, `docs/user/` guides that make the claims, `context7.json`, the latency chart SVGs.
- Evidence: a new campaign report under `docs/development/reports/`; research drivers under `development/research/` for the new measurements.
- Library code and public API: unchanged.
- Measurement resources: about four to five hours of a quiet host with the container runtime, plus short runs against the contributor's Atlas deployment configured in `.env`.
