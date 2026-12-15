# FAQ

## Is this library ready for production use?

Yes. It follows [semantic versioning](reference/compatibility.md), and CI checks every code change with 100% code coverage, integration tests against real MongoDB replica sets, concurrency stress tests, performance and memory regression guards, strict linting and security checks. Check the [requirements](getting-started/installation.md#requirements) and [whether caching fits your workload](getting-started/should-you-use-this.md).

## Is this another AI slop library?

No. The maintainer, a professional software engineer, prototyped the cache in 2024 to solve a production problem, then completed and extended it into a public library in 2026. Coding agents assist with implementation, but the maintainer defines the tasks, designs the architecture, and reviews the code by hand before it merges.

## Can I introduce caching gradually into an existing application?

Yes. Switch selected reads to a cached view of a collection; writes and other reads keep using PyMongo. To roll back, switch them back. Caching never changes stored documents. See [rollback to plain PyMongo](reference/api.md#rollback-to-plain-pymongo).

## Do I need Redis or another external caching service?

No. Each process caches in its own memory, and `SharedCacheManager` shares one cache among workers on the same host. Workers on different hosts do not share results. Compare [other caching layers](getting-started/should-you-use-this.md#choose-the-caching-layer).

## Can cached reads return stale data?

Yes, until the cache processes the change-stream event for a write. The delay depends on network latency, application activity and stream health, with no guaranteed maximum; see [how long a cached read can stay stale](usage/consistency.md#how-long-a-cached-read-can-stay-stale). Read through PyMongo when a request must see current data.

## What happens if MongoDB change streams become unavailable?

Once the manager detects the failure, reads bypass the cache and behave like plain PyMongo reads. It reconnects automatically, and caching resumes once the stream is healthy. If the connection stops responding without an error, the manager notices after a short timeout and empties that database's cache. See [how long a cached read can stay stale](usage/consistency.md#how-long-a-cached-read-can-stay-stale) and [retry and error handling](operations/deployment.md#retry-and-error-handling).

## Will caching always improve application performance?

No. In local measurements, a miss took 47–470 µs longer than a direct read, each cached database keeps a change stream open, and frequent writes can invalidate results before they are reused. See [what caching costs](benchmarks/index.md#what-caching-costs).
