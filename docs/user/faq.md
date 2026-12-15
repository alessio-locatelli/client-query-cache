# FAQ

## Is this library ready for production use?

Yes. It follows [semantic versioning](reference/compatibility.md), and CI checks every code change with 100% code coverage, integration tests against real MongoDB replica sets, concurrency stress tests, performance and memory regression guards, strict linting and security checks.

## Is this another AI slop library?

No. The maintainer, a professional software engineer, prototyped the cache in 2024 to solve a production problem, then completed and extended it into a public library in 2026. Coding agents assist with implementation, but the maintainer defines the tasks, designs the architecture, and reviews the code by hand before it merges.

## Can I introduce caching gradually into an existing application?

Yes.

- [Switch individual reads to a cached view](usage/cached-reads.md)
- [Roll out caching behind a feature flag](examples/fastapi.md#feature-flagged-rollout)
- [Roll back to plain PyMongo](reference/api.md#rollback-to-plain-pymongo)

## Do I need Redis or another external caching service?

No.

- [Compare this library with Redis and other caching layers](getting-started/should-you-use-this.md#choose-the-caching-layer)
- [Share cached results among workers on one host](getting-started/choose-a-manager.md)
