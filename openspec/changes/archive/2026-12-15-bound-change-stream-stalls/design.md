# Design

## Context

Each `DatabaseStreamSupervisor` (synchronous thread or asyncio task) iterates its database change stream with `ChangeStream.next()`, which loops over `try_next()` until an event arrives. Availability is a native per-database flag with a generation counter: `set_database_available(False)` makes lookups bypass and rejects every admission whose capture predates the transition. In the shared owner, the same flag is mirrored into the mapped index that workers read directly. `_clear_namespaces_for_database()` already clears a database when stream continuity is lost or the worker fails. The `SharedCacheServer` owner runs its streams through the same synchronous `ChangeStreamCoordinator`, with a fixed 100 ms await and a separate three-second progress expiry fed by a command listener on its own client.

PyMongo's change stream resumes internally inside `try_next()` after a resumable error, so a stalled `getMore` followed by a blocked resume never reaches the supervisor as an error. In the campaign's stall measurements, hits continued while that internal resume waited 30 s for server selection.

## Goals / Non-Goals

**Goals:**

- Stop hits within a bounded time after the stream stops receiving poll responses, with no new work on the hit path. The requirements are in `specs/change-stream-coherency/spec.md` and `specs/shared-worker-cache/spec.md`.
- Recover from a stall that affects only the stream's connection without waiting for PyMongo's monitoring to fail.

**Non-Goals:**

- A maximum entry age ([#521](https://github.com/alessio-locatelli/client-query-cache/issues/521)).
- Detecting event-delivery backlogs while polls keep succeeding.
- New public options, health states, bypass reasons or telemetry.

## Decisions

### D1. Bound each poll with a PyMongo deadline

The supervisor calls `try_next()` inside `pymongo.timeout(deadline)`. A healthy poll returns within `max_await_time_ms` plus a round trip. A stalled one raises a timeout error at the deadline, abandons the stalled connection and returns control to the supervisor, which then handles the stall (D3).

A throwaway prototype against the disposable replica set and `FaultableProxy` confirmed the PyMongo behavior for both execution models. With a 3 s deadline, idle polls returned `None` every second, including with client `timeoutMS=500` and `socketTimeoutMS=1500`. A paused proxy raised `NetworkTimeout` (`timeout` true) after 3.0 s, and PyMongo's internal resume attempt issued no command after the deadline had passed. The `getMore` kept `maxTimeMS` equal to `max_await_time_ms`.

Alternatives:

- **Watchdog thread or event-loop timer** that flips availability when the last poll is too old. Pros: leaves the polling loop alone. Cons: one more thread per synchronous coordinator or one timer per database. It still needs a per-poll progress signal, so the polling loop changes anyway. It cannot unblock a stalled connection, so after a stall that affects only the stream's connection, caching stays disabled until PyMongo's monitoring fails, possibly never. Unknowns: none.
- **Native clock check on every hit**, as the shared mapped reader does with progress timestamps. Pros: precise expiry from the last response. Cons: adds a clock read to every process-local hit, needs the same progress signal, and does not unblock the stream either. Unknowns: whether the cost is measurable; it is not needed.
- **Command listener**, as the owner's `UpstreamProgress` does. Cons: the process-local client is caller-constructed and PyMongo accepts listeners only at construction, and a listener would also count the application's own `aggregate` and `getMore` commands.
- **Relying on the client's `timeoutMS` or `socketTimeoutMS`.** Cons: they belong to the application. With `socketTimeoutMS=5000`, the campaign measured 20 s of stale hits because the internal resume waited for server selection.

Conclusion: the deadline. No further research is needed.

### D2. Deadline of `max_await_time_ms` plus two seconds, without an option

The constant lives in `_core/stream_options.py`. With the default await, the deadline is 3 s, the same as the owner's progress expiry. The owner's 100 ms await gives 2.1 s, so its supervisor reacts before progress expiry fires.

Alternatives:

- **A fixed 3 s deadline.** Cons: a `max_await_time_ms` override of 3 s or more would time out healthy idle polls.
- **A public grace option.** Cons: no workload has shown a need for one. A slow network or server already fits inside two seconds of grace, and longer server waits are configured through `max_await_time_ms`.

Conclusion: two seconds of grace, no option. Neither alternative needs follow-up work.

### D3. Clear the database after a stall and reopen from the current position

On a stall, the supervisor first sets `RECONNECTING`, which makes the database unavailable and advances its availability generation. It then logs a warning naming the database, discards the saved resume token, clears the database's namespaces, and reopens through the existing `_reopen_with_backoff`. The new stream starts at the current position, so it neither replays the stall period nor needs to. A read that refills the cache after the reopen reads MongoDB's current state, and later events invalidate it as usual. The maintainer chose this policy.

Alternatives:

- **Keep entries and resume hits after a poll returns no events.** Pros: keeps a warm cache after stalls on quiet databases. Cons: a database written at least once per await interval never returns an empty poll, so it needs a fallback that clears anyway, plus a new catch-up state in both execution models.
- **Keep entries and resume after processing the first response.** This is close to what the owner did before. Cons: if the stall accumulated more events than one response carries, stale entries are served after recovery.
- **Keep entries until an event's `clusterTime` passes a server time read after the stall.** Cons: needs an extra command after every stall and depends on `operationTime` semantics, including cluster-time gossip through `mongos`.

Unknowns: the refill cost depends on the workload; the stall report measures recovery in the experiment. No follow-up work is needed.

### D4. Any timeout raised by the bounded poll is a stall

The supervisor treats a `PyMongoError` whose `timeout` attribute is true as a stall. This covers the stalled `getMore` and also a server-selection timeout of PyMongo's internal resume once the deadline has passed. Other errors keep the existing handling, which retains cached data while the resume token is known.

Alternative: treat only `NetworkTimeout` as a stall. Cons: the internal resume could again keep a database available while it waits for server selection, which is the blind spot the campaign observed. Trade-off: a failover that keeps a poll from completing before its deadline now clears that database's cache. Conclusion: no follow-up needed.

### D5. Replace `ChangeStream.next()` with an equivalent `try_next()` loop

A deadline around `next()` would span several idle polls and time out healthy streams, so the supervisor iterates `try_next()` itself. Like `next()`, it continues while `alive` is true and handles a closed stream as a stream failure. Telemetry records one `stream_polls` count per call to this loop, as it did per `next()` call, so the requirements in `openspec/specs/stream-cost-observability/spec.md` stay true.

Alternative: record one poll per `try_next()` call. Cons: it changes a public counter's meaning, along with its documentation and the await benchmark's expectations, without a need. No follow-up needed.

### D6. One deadline context per supervisor

`pymongo.timeout()` returns a reusable context that computes its deadline on entry. Each supervisor creates one and enters it for every poll. The context variables it sets belong to the supervisor's own thread or task, so other operations on the client keep their own timeouts. Measured with `timeit`, entering and exiting a reused context took 0.51 µs, against 0.69 µs when a new one is created for each poll. Only the stream processes this per poll; hits never touch it.

Each worker thread or task starts with an empty `contextvars.Context()` instead of a copy of the activating caller's context. An asyncio task copies its creator's context, so a `pymongo.timeout()` around the read that started the stream would otherwise cap every later poll at that caller's deadline and keep the database unavailable once it passed; a free-threaded build's threads copy it too. Resetting only PyMongo's timeout variables would depend on its private `_csot` module, and the stream has no use for a request's other context variables, such as tracing or logging state.

### D7. The shared owner keeps progress expiry as a backstop

The owner's supervisors get the deadline through the shared code path, as the maintainer chose. Progress expiry still covers failure modes that a deadline inside the supervisor cannot address, such as a suspended or deadlocked owner. With the 100 ms owner await, a stalled owner stream makes the database unavailable after about 2.1 s, so workers see `stream_unavailable` instead of `progress_expired`. The test owner's 0.6 s expiry still fires first, so the existing progress-expiry tests keep testing expiry.

### D9. The owner clears a database when its expired progress revives

Progress expiry only stops hits. Before this change, the first successful `aggregate` or `getMore` after an expiry made the database's retained entries servable again, although the events delivered by that response, or by later ones after a resume, had not been applied yet. A suspended owner can resume without any poll raising an error, so the stalled-poll handling from D3 never runs. `UpstreamProgress` now publishes each successful response before recording it, and `SharedCacheOwner._publish_progress` clears the database, using the helper that the supervisors' clearing also uses, when the previous successful response is older than the progress expiry. The clearing runs under the progress lock and before the native progress update, so neither mapped lookups nor owner requests can serve an entry until it is gone. Clearing bumps the namespace epochs, so captures taken before the expiry cannot be admitted, as in D3.

Alternatives:

- **Clear from the supervisor when it notices a gap between polls.** Cons: the supervisor runs after the response that revived progress, which leaves a window in which retained entries are servable.
- **Clear inside the shared index when `set_progress` revives an expired lease.** Cons: the index only receives what `SharedOwnerCore` publishes; the namespaces, epochs and lag samples that clearing updates belong to the core, so the index would need to call back into it.

Conclusion: clear in `_publish_progress` before reviving progress. No follow-up needed.

### D8. Reproduce a stall of the stream's connections in the existing experiment

A `FaultableProxy` subclass frames each client-to-server OP_MSG and recognizes database change-stream commands: an `aggregate` with a `$changeStream` stage, or a `getMore` on `$cmd.aggregate`. While a stream fault is active, the proxy holds such a message and everything after it on that connection. Other connections, including PyMongo's monitoring, keep working. The subclass keeps framing out of the base proxy, which other benchmarks use for byte accounting.

`development/research/stream_stall/run.py` gains `local-stream-only` and `shared-stream-only` variants. They keep the fault for a fixed 15 s, then lift it and observe recovery. A fixed window is needed because the fault starts with the stream's next command, so an invalidation that was already in flight can cause an ordinary miss right after the pause, and that miss cannot be told apart from a fallback read. The analysis adds the time stale hits continued, stale results among fallback reads, and stale hits after the fault ended. Running the new variants before the library change gives the comparison.

Alternatives:

- **Patching the stream inside the process.** Cons: does not reproduce a network stall or PyMongo's timeout and resume behavior.
- **A new harness or host packet filtering.** Cons: duplicates the proxy and needs host network privileges.

Conclusion: extend the proxy. No follow-up needed.

## Risks / Trade-offs

- [A slow but healthy poll, such as one delayed by a long event-loop block or an overloaded server, exceeds the deadline] → the database is cleared and refilled from MongoDB. With two seconds of grace beyond the configured await, this only happens when invalidations are already seconds behind.
- [Any gap of more than three seconds between the owner's successful polls, such as a replica-set election, now clears that database's shared cache, even when the stream resumes from its token] → the owner cannot tell whether the resumed responses have been applied before progress revives, so retained entries are discarded as in D3.
- [Every stall clears the database's cache, which adds MongoDB reads after an incident] → the maintainer accepted this cost for the guarantee in D3. The warning log identifies the database.
- [Reusing the context returned by `pymongo.timeout()` relies on it being re-entrant in sequence] → the PyMongo compatibility job runs the collection and shared-cache tests, whose managers poll through the reused context, against the minimum and every other supported PyMongo release.
- [The `try_next()` loop must stay equivalent to `ChangeStream.next()`] → stream unit tests cover events, empty polls, closed streams and failures in both execution models.
