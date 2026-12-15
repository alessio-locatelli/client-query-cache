# Silent change-stream stalls

This report measures how long cached hits continue when a change stream silently stops receiving responses, and how the managers recover once the stall ends. It replaces the stall section of the [December 2026 documentation evidence campaign](../documentation-evidence/2026-12/summary.md), whose process-local results predate the stream poll deadline from [issue #626](https://github.com/alessio-locatelli/client-query-cache/issues/626); that section remains in the Git history. The [consistency guide](../../../user/usage/consistency.md#how-long-a-cached-read-can-stay-stale) cites these results. Raw outputs remain untracked.

## Method

`development/research/stream_stall/run.py` puts a proxy between a cache client and a local replica set and stalls it: the proxy keeps the connections open and forwards nothing, so the client receives no error. A direct writer commits one update every 100 ms throughout. The reader runs in a child process, reads one document through a cached view every 10 ms, and records the start, completion and outcome of every read, PyMongo command events and, for process-local managers, the stream health.

Two faults are measured:

- **Client-wide stall** (`FaultableProxy`): every connection of the proxied client stops, including PyMongo's monitoring connections. Process-local variants send the manager's whole client through the proxy, so their fallback reads stall too. The shared variants send only the owner's client through the proxy; the worker's own client stays direct. A repetition ends 10 s after the first completed fallback read, or at a 120 s deadline.
- **Stream-only stall** (`ChangeStreamFaultProxy`): the proxy holds only connections that carry a database change-stream `aggregate` or its `getMore`, starting with the stream's next such command, at most about 0.1 s after the fault begins. Monitoring connections, ordinary reads and writes keep working. The fault lasts 15 s and is then lifted. A repetition ends 10 s after the first hit that follows the lift, or at the deadline.

Each repetition reports:

- **Hits continued**: when the last stale hit before the lift ended, measured from the start of the fault. A hit is stale when a newer revision had been acknowledged before the read started. Measured from the acknowledgement of the first write that the stale value did not reflect, staleness was up to 0.2 s shorter.
- **Outdated fallback reads**: reads that bypassed the cache during the fault and still returned an older revision than one already acknowledged.
- **Pre-fault hits after the lift**: hits after the lift that returned a revision older than the newest one acknowledged before the lift, that is, an entry that the stall could have invalidated.

No repetition reached the deadline, so no observation is censored.

## Environment

All runs used one host on 2026-12-15.

| Item             | Value                                                                        |
| ---------------- | ---------------------------------------------------------------------------- |
| CPU              | AMD Ryzen 3 210, eight logical CPUs                                          |
| Operating system | Fedora 45 Toolbx container, Linux 7.3.8, glibc 2.44, Podman 6.2.1            |
| Python           | CPython 3.15.2                                                               |
| PyMongo          | 4.20.3                                                                       |
| MongoDB          | pinned `mongo:9.0.9` single-member replica set, limited to one CPU and 1 GiB |

These were the latest stable MongoDB, PyMongo and Python releases. The baseline ran the library code of `main` at `1c701dc`, before the poll deadline; the results ran the library code with the poll deadline. Both used the same experiment driver.

## Client-wide stall

Five repetitions per variant with the poll deadline; ranges span the repetitions:

| Variant                                | Hits continued, s | First fallback read                                                                            |
| -------------------------------------- | ----------------: | ---------------------------------------------------------------------------------------------- |
| `CacheManager`, PyMongo defaults       |  2.98 (2.98–2.99) | blocked 55.1–55.7 s, then failed with PyMongo's `_OperationCancelled`, an `AutoReconnect` type |
| `CacheManager`, `timeoutMS=2000`       |  2.98 (2.97–2.99) | `NetworkTimeout` after 2.0 s, five times                                                       |
| `CacheManager`, `socketTimeoutMS=5000` |  2.98 (2.98–2.99) | blocked 15.3–15.6 s, then `NetworkTimeout`                                                     |
| `SharedCacheManager`, defaults         |  2.05 (2.03–2.08) | about 790 direct misses succeeded, each within 4 ms                                            |

Every process-local manager stopped hits at its 3 s poll deadline, independently of the client's timeout settings. Before the deadline, the campaign measured 58.6 s with PyMongo defaults, 20.2 s with `socketTimeoutMS=5000` and 2.0 s with `timeoutMS=2000`: the stream now ignores the client's `timeoutMS`, so that last variant stops hits about one second later than before. The shared owner's 2.1 s poll deadline stopped worker hits before its 3 s progress expiry, which had stopped them at 2.9 s. The polls that missed their deadline had started before the fault, so hits stopped slightly earlier than the deadline.

The process-local fallback reads still depend on the client: the stall also blocked their connections, as in the campaign. With PyMongo defaults, the reopened stream's `aggregate` failed 28.5 s after the fault began, when the stalled monitoring check failed, and the first fallback read failed after 55 s.

## Stream-only stall

Before is the baseline without the poll deadline, with three repetitions per variant; after has five:

| Variant              | Library | Hits continued, s                | Reads during the fault                                     | First hit after the lift, ms | Pre-fault hits after the lift |
| -------------------- | ------- | -------------------------------- | ---------------------------------------------------------- | ---------------------------: | ----------------------------: |
| `CacheManager`       | before  | 15.00 (15.00–15.01), to the lift | hits, except one ordinary miss right after the fault began |                        22–23 |                             0 |
| `CacheManager`       | after   | 3.09 (3.08–3.09)                 | about 940 misses, each within 5 ms, none outdated          |                        24–36 |                             0 |
| `SharedCacheManager` | before  | 3.06 (3.05–3.06)                 | about 960 misses, each within 5 ms, none outdated          |                        51–75 |                             0 |
| `SharedCacheManager` | after   | 2.16 (2.14–2.17)                 | about 1,020 misses, each within 6 ms, none outdated        |                        85–95 |                             0 |

Without the deadline, PyMongo's monitoring kept succeeding, so nothing ended the process-local manager's stale hits until the fault was lifted. With the deadline, both managers stopped hits within the deadline of the held poll. From then until the fault ended, they served every read from MongoDB with current data, and they resumed caching within 0.1 s after the fault ended. As in the baseline, no hit after the fault returned an entry that the fault could have invalidated. The baseline managers resumed their streams and applied the missed changes, so these runs do not show the effect of clearing the database: a manager clears it because its reopened stream starts from the current position and skips the changes made during the fault.

## Reproduce

Inside the contributor container:

```bash
source development/scripts/testcontainers-bridge.sh
uv run -- python -m development.research.stream_stall.run --output-dir /tmp/agents/stall
```

The run takes about 16 minutes. For the baseline, restore the library code of `1c701dc`, run the two stream-only variants, and restore the current code:

```bash
git restore --source=1c701dc -- src/
uv run -- python -m development.research.stream_stall.run --variants local-stream-only shared-stream-only --repetitions 3 --deadline-seconds 60 --output-dir /tmp/agents/stall-before
git restore -- src/
```

It takes about three minutes.

## Limits

One host, one local replica set and one fault shape: a proxy that stops forwarding while keeping connections open. The stream-only fault matches change-stream commands by name, so other failures, such as a server that keeps answering heartbeats while its oplog reads stall, can behave differently. The reader polls one document from one thread every 10 ms, so a stale window shorter than that can go unobserved.
