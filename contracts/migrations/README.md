# Open a development lake with USEquity 1.0.0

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
