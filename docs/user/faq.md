# FAQ

## Is this library ready for production use?

Yes.

- CI runs integration and end-to-end tests against real MongoDB replica sets, covering all supported read methods, a wide range of query shapes, and failure scenarios such as server errors, network failures, and unhealthy change streams.
- The library is carefully designed with performance in mind and uses Rust for [performance-critical components](https://github.com/alessio-locatelli/client-query-cache/blob/main/src/shared-index/src/local_cache.rs). We [benchmark cache costs](benchmarks/index.md), [stress-test concurrent reads and writes](https://github.com/alessio-locatelli/client-query-cache/blob/main/docs/development/concurrency-stress-tests.md), and check for regressions with [CI guards](https://github.com/alessio-locatelli/client-query-cache/blob/main/CONTRIBUTING.md#required-checks) and [required before-and-after measurements](https://github.com/alessio-locatelli/client-query-cache/blob/main/AGENTS.md#general).
- We follow [semantic versioning](reference/compatibility.md) to ensure predictable releases and backward compatibility within stable major versions.
- We maintain rigorous code quality and development standards, including 100% code coverage, strict linting, automated security checks, and manual code review.
- All public APIs are documented, [supported environments](getting-started/installation.md#requirements) are explicitly defined, and compatibility is continuously tested in CI.

## Is this another AI slop library?

No.

The maintainer, a professional software engineer, prototyped the client-side cache in 2024 to solve a production problem, then completed and extended it into a public library in 2026. Coding agents assist with implementation, but the maintainer defines the tasks, designs the architecture, and reviews the code by hand before it merges.

## Can I introduce caching gradually into an existing application?

Yes.

- [Switch individual reads to a cached view](usage/cached-reads.md)
- [Roll out caching behind a feature flag](examples/fastapi.md#feature-flagged-rollout)
- [Roll back to plain PyMongo](reference/api.md#rollback-to-plain-pymongo)

## Do I need Redis or another external caching service?

No.

- [Compare this library with Redis and other caching layers](getting-started/should-you-use-this.md#choose-the-caching-layer)
- [Share cached results among workers on one host](getting-started/choose-a-manager.md)
