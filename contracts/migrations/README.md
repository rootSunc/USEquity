# Upgrade an existing lake

Set `USEQUITY_ROOT` to the lake you want to upgrade. Use the same installed
version for the preview and the upgrade. On Windows, keep the lake in place.
Cleaning up a copied lake can delete files from the original.

1. Run `useq upgrade` to preview changes. Run `useq upgrade --apply` to
   apply them. This step does not download any data.
2. With SEC facts and filings present, refresh
   [stored quarterly financials](0.2.0/fundamentals.md) offline with
   `useq repair --fundamentals`.
3. Run `useq sync` to refresh [adjustment factors](0.2.0/adj_factors.md)
   and [returns](0.2.0/returns.md). Allow space for a second copy of the
   returns table and temporary files.
4. To reproduce an older study, follow the
   [replay instructions](0.2.0/receipts.md).
