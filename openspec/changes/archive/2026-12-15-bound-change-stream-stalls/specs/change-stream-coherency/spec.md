# Spec Delta

## ADDED Requirements

### Requirement: Stream polls have a deadline

Each change-stream poll SHALL have a deadline of the manager's `max_await_time_ms` plus two seconds. The deadline SHALL include the driver's resume attempts within the poll and SHALL apply regardless of telemetry and of the client's timeout settings. It SHALL NOT change the timeouts of other operations on the client. A poll that returns before its deadline, with or without events, SHALL keep the stream healthy.

#### Scenario: An idle stream stays healthy

- **WHEN** a healthy stream's polls return no events for longer than its deadline, including with a `max_await_time_ms` override longer than two seconds
- **THEN** cached hits continue and health stays `healthy` without the stream reopening

#### Scenario: The client sets shorter timeouts

- **WHEN** the client's `timeoutMS` or `socketTimeoutMS` is shorter than the manager's `max_await_time_ms`
- **THEN** idle polls still complete without failing the stream

#### Scenario: Application operations share the client

- **WHEN** the application runs reads and writes on the client while its stream polls
- **THEN** those operations use the client's own timeout settings

#### Scenario: A caller's timeout surrounds activation

- **WHEN** a read inside a caller's `pymongo.timeout()` block starts a database's stream and that block's deadline passes
- **THEN** the stream's later polls use only their own deadline and the stream stays healthy

### Requirement: A stalled poll disables caching

When a poll does not complete before its deadline, the manager SHALL make the database unavailable before any cleanup, then clear that database's cached data, discard its saved resume position, and restore availability only after a new stream opens from the current position. Only the stream's own poll responses SHALL keep a database available. Enforcing the deadline SHALL add no work to cache hits.

#### Scenario: The stream stops responding

- **WHEN** the stream's connection stays open but no poll response arrives before the deadline
- **THEN** reads for that database bypass the cache with the `stream_unavailable` reason, health reports `reconnecting`, and a warning names the database

#### Scenario: The driver cannot resume within the poll

- **WHEN** a poll fails with a resumable error and the driver's resume attempt within the poll does not finish before the deadline
- **THEN** the manager handles the poll as stalled

#### Scenario: Other operations on the client succeed

- **WHEN** application reads on the same client succeed while the stream's poll is stalled
- **THEN** the database stays unavailable until a new stream opens, and those reads return MongoDB's current data

#### Scenario: A read spans the stall

- **WHEN** a read begins cache admission before a stall is detected and completes after it
- **THEN** its result is not admitted

#### Scenario: The stream reopens after a stall

- **WHEN** a new stream opens after a stall
- **THEN** no entry cached before the stall is served, and later reads refill the cache

### Requirement: Stall guidance keeps staleness unbounded

Public guidance SHALL describe the poll deadline as a limit on how long a stream without poll responses can serve cache hits, state that a stall clears the database's cached data, and keep stating that no maximum staleness is guaranteed.

#### Scenario: A reader looks up the stall bound

- **WHEN** a reader looks up how a manager handles a stalled stream
- **THEN** the guide states that the deadline does not limit write-to-invalidation latency, entry age, the processing of events already received, or cursor snapshots, and that it is a poll deadline rather than a guaranteed recovery time

## MODIFIED Requirements

### Requirement: Sync and asyncio recovery are equivalent

The synchronous worker and asyncio task SHALL implement equivalent startup, shutdown, retry, resume, poll-deadline, and clear-on-uncertainty semantics.

#### Scenario: A resumable interruption occurs

- **WHEN** a temporary stream interruption occurs with resumable history available
- **THEN** each execution model reconnects with the saved token and restores cache eligibility only after recovery succeeds

#### Scenario: A poll misses its deadline

- **WHEN** a poll does not complete before its deadline
- **THEN** each execution model makes the database unavailable, clears its cached data, and reopens from the current position

#### Scenario: Shutdown is in progress

- **WHEN** synchronous or asyncio shutdown waits for stream cleanup
- **THEN** each execution model bypasses cache use throughout that wait

### Requirement: Await-time guidance explains timeout limits

Public guidance SHALL describe `max_await_time_ms` as an upper bound on an idle `getMore` wait, not a guaranteed bound on event delivery. It SHALL state the poll deadline derived from it, and explain that polls do not use the client's PyMongo timeout settings while opening and reopening a stream do.

#### Scenario: A caller chooses an await-time override

- **WHEN** the caller reads the manager argument documentation
- **THEN** it distinguishes idle `getMore` waiting from delivery latency, states the resulting poll deadline, and identifies which stream operations use the client's PyMongo timeout settings
