# Refresh quarterly financials

Finish loading SEC facts and filings, then run `useq repair --fundamentals`.
Repeat this step after importing an older SEC copy. The command works
offline and replaces the stored table in a new snapshot. Quarters that
lack supporting data can disappear. Allow space for both copies and
temporary files. Save any older results you need before snapshots expire.

Use Python's `as_of` option or the SQL macro `fundamentals_as_of` for
historical queries. A date includes the full New York day. A timestamp
must include a UTC offset and includes filings accepted at that instant.
Rows without an acceptance time are unavailable for these queries.

A plain SQL scan or Python read without a cutoff uses stored quarters.
Check those values after the refresh.

For historical issuers, `usequity.repair.filing_references` proposes missing
issuer and filing records from a local SEC submissions archive and stored
cover pages. Check issuer, accession, form and filing date before importing.
Rebuild all vintages together after restoring acceptance times. An unlinked
copy disappears from the standard table only if the same observation and
value exist in an accepted filing for the same issuer, form and day.
Raw company facts and distinct historical vintages remain available.
