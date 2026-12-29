# Design

## Context

Shared-cache fault scenarios exercise a separate owner protocol. Independent
workers each have their own stream and cache, so the harness must observe
each worker separately.

## Decisions

### Test harness

Use a small test-only process harness with the public direct and asynchronous
cache-manager read paths. Each worker has a control pipe for reads, snapshots,
fault injection and shutdown. The harness starts a replacement by killing the
old process and waiting for a newly started process to become ready. The tests
do not run a timed request schedule or replay a historical warmup workload.

Use the existing `FaultableProxy` for TCP connection loss. It forwards through
the harness-side Python byte proxy because the library ships no relay. Inject the
MongoDB history-lost error (code 286) at an independent worker's real
change-stream reopening path so the manager's production recovery code clears
the cache without waiting for server oplog rollover. Subsequent stream
opens and document reads use the real MongoDB instance. Use MongoDB's
`replSetStepDown` on a disposable three-member topology to cause a real
election. The three-member topology uses host networking and loopback member
addresses so both the test process and replica-set discovery can reach each
member.

For independent workers, cut the existing sockets immediately and keep the
fault armed until a `getMore` fails. If the cut does not interrupt a poll,
sever the proxy sockets from the next `getMore` command-start callback, after
PyMongo has checked out its connection. Assert that a poll fails as well as
that a stream reopens. The callback only shuts down sockets; the async fault
operation waits for socket closure after the poll fails. Cutting sockets
between polls can leave the server cursor usable through a new connection,
so a TCP cut alone does not establish that a stream must reopen. This path
was reproduced against real MongoDB while investigating
[issue #342](https://github.com/alessio-locatelli/client-query-cache/issues/342).

Exercise the next-poll callback deterministically with a control operation
that omits the immediate cut. Require one callback cut and a failed poll in
each worker before checking recovery. This uses the same real TCP proxy and
recovery assertions as the immediate-cut cases.

Run two workers per applicable path. For replacement, keep the second worker
alive to check that it also serves the current revision.

### End the timing study

The [V8 outcome](../../../../docs/development/reports/worker-fault-recovery/research-outcome.md)
records why the observer check stopped the experiment. Measuring recovery
under load could help an operator choose a readiness timeout for a specific
deployment. Here the instrumentation changed the latency and CPU costs the
study needed to compare, even at the slower sampling rate.

Keep the regression harness and retire the quantitative runner and analysis.
No further research is required for this change. A new study would need a
specific operational decision and a pilot showing that the observer stays
within the registered limits. Its design would also need to distinguish group
recovery from surviving workers' progress, report stale reads, account for
replacement warmup and terminated workers' CPU, and classify write failures
before fault injection.
