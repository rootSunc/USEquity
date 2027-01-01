# Upgrade a lake

## From 1.2.0 to 1.3.0

The [1.3.0 contract](../v1.3.0.json) changes no dataset, column or key.
Upgrade the package, and install the timer again if this lake has one.
No repair is needed.

## From 1.1.0 to 1.2.0

The [1.2.0 contract](../v1.2.0.json) changes no dataset, column or key.
Upgrade the package, and install the timer again if this lake has one.
No repair is needed.

## From 1.0.0 to 1.1.0

The [1.1.0 contract](../v1.1.0.json) adds flags and corrects derived tables.
No column or key changes.

1. Stop scheduled runs and note the current snapshot from `useq status`.
2. Run `useq upgrade` to list the repairs, then `useq upgrade --apply`. It
   puts the last sale back where an official close lies far outside the day's
   trades, and gives every traded day to the security that held the ticker
   then. It downloads nothing and backs up the catalog first.
3. Run `useq repair --fundamentals` to add
   [net income](1.1.0/fundamentals.md) for more filings. It downloads nothing.
4. Run `useq sync`. It rebuilds [events](1.1.0/security_events.md),
   [factors](1.1.0/adj_factors.md), [returns](1.1.0/returns.md),
   [share counts](1.1.0/shares_outstanding.md) and
   [valuations](1.1.0/valuation_metrics.md) from stored rows. Allow space
   for a second copy of these tables.
5. Review the [reader changes](1.1.0/receipts.md) before replaying a study.

## From a development build to 1.0.0

The first public release uses the [1.0.0 contract](../v1.0.0.json).
New lakes created with this release need no migration. Follow these steps
only for data created with an earlier development build.

Set `USEQUITY_ROOT` to the lake you want to upgrade. Use the same installed
version for the preview and the upgrade. On Windows, keep the lake in place.
Cleaning up a copied lake can delete files from the original.

1. Run `useq upgrade` to preview changes. Run `useq upgrade --apply` to
   apply them. This step does not download any data.
2. With SEC facts and filings present, refresh
   [stored quarterly financials](1.0.0/fundamentals.md) offline with
   `useq repair --fundamentals`.
3. If you have reviewed OTC distributions, check the
   [noncash proceeds fields](1.0.0/otc_settlements.md). Run `useq sync`
   to refresh [adjustment factors](1.0.0/adj_factors.md)
   and [returns](1.0.0/returns.md). Allow space for a second copy of the
   returns table and temporary files.
4. If you multiply share counts by prices, check the
   [depositary ratio and unit flags](1.0.0/shares_outstanding.md) and
   [rebuild valuations](1.0.0/valuation_metrics.md).
5. To reproduce an older study, follow the
   [replay instructions](1.0.0/receipts.md).
