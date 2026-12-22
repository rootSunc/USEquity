# Contract changes

Each release ships `contracts/v<package>.json` in the wheel. The Python function
`usequity.contracts.committed()` reads that resource. Compare it with `build()`
to check the installed reader.

Raise the dataset's `schema_version` for changes to fields, keys, time,
partitions, sort or output order, uniqueness, availability, facts, prices,
intervals, rules or derivation versions. Record the migration in
`contracts/migrations/<version>/<dataset>.md`. For SQL macro or shared read
changes raise `reads.version` and update `receipts.md`. Tests compare with
the highest earlier package version, using a preserved contract fixture
for the initial release.

## Applying a migration

Set `USEQUITY_ROOT` to the intended lake. Test on a separate copy first.
Use the same installed reader for preview and application.

1. Preview catalog migrations with `useq upgrade`. Apply pending ones with
   `useq upgrade --apply`. A catalog upgrade does not re-fetch source data.
2. Follow the version's dataset notes. With the SEC facts and filings present,
   [fundamentals v2](0.2.0/fundamentals.md) uses `useq repair --fundamentals`.
   It regenerates stored vintages locally. Derived tables whose inputs or rule
   version changed are also rebuilt during their normal sync step. See
   [returns v3](0.2.0/returns.md) for the one-time rebuild and its checks.
3. For a source table, use its documented import or refill path. Date-range
   price backfill fills gaps and leaves previously covered rows in place.
   Replacing a source schema requires its own migration.
4. For existing freezes see [receipt compatibility and replay](0.2.0/receipts.md).
