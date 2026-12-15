# Use cases

These hypothetical examples show where a repeated MongoDB read can save a round trip and where an application needs current data. A cached result can stay stale after a write until the cache processes the change, which took milliseconds in measurements with a healthy change stream; see [how long a cached read can stay stale](usage/consistency.md#how-long-a-cached-read-can-stay-stale) and [which queries can be cached](reference/api.md#bypass-conditions).

## Travel: reuse destination content across itineraries

Search cards, itineraries and saved trips can all look up the same destination description by `_id`, even when dates and passenger counts differ. An editor’s change removes the cached description once the change event is processed. At booking, the reservation system still needs to check the current price and seat availability.

## Retail: separate catalogue content from stock

Product pages often reuse the same size guide. If stock and the guide live in the same document, each sale that updates stock can invalidate the cached guide. When they already have separate lifecycles, storing them in separate documents lets a lookup by the guide’s `_id` stay cached across stock changes.

A catalogue page such as “rainwear, sorted by product code” may also repeat. A write anywhere in its collection normally invalidates the cached list. Measure reuse under actual write traffic, and validate prices, promotions and stock before accepting an order. See [which writes invalidate a result](usage/cached-reads.md#filters-sorting-and-collation).

## Logistics: display delayed status, authorise from current data

A parcel portal can cache depot directions or a parcel’s latest recorded milestone if customers can see “in transit” after a depot scan. Scans from another service also trigger invalidation. Before releasing a parcel, the depot must check its current status and the recipient’s authority to collect it.

## Reporting: poll a status, coordinate the job elsewhere

A browser polling an export’s status can reuse the same document between progress updates. It may still display “preparing” after the file is ready. Use the job system to claim work and prevent duplicate exports, and check download permission before serving the file.

## Workers that share hot data

If requests for the same product land on different workers, a shared cache can let one worker reuse another’s result. Workers serving entirely different tenants may see little overlap. Check [which workers may share a cache connection](operations/shared-cache.md#security-and-monitoring) and [compare the two managers](getting-started/choose-a-manager.md).

## Find candidates in your application

Follow two common user journeys and list the reads behind each. Look for queries they repeat between writes, then [measure the effect on your workload](benchmarks/index.md).
