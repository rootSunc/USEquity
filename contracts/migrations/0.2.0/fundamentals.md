# Fundamentals v2

The cutoff is inclusive for an exact EDGAR acceptance timestamp. A date
includes filings accepted before the following midnight in New York. Each
cumulative difference has an additional cutoff at its own filing's acceptance.
For equal timestamps the same filing is preferred for the earlier period,
then the greatest accession. For the latest visible version the greatest
accession breaks ties. Unknown acceptance never qualifies for a timed read
or a subtraction. Direct disclosures remain in storage.

Python reads with an as-of date or timestamp and the SQL macro use the raw
facts and submissions at the selected snapshot, including on v1 lakes.
A raw SQL scan of the table and Python reads without a cutoff use stored
vintages. Finish the SEC fill first, then regenerate those vintages locally
with `useq repair --fundamentals`. This offline command replaces the table
in one snapshot, including removal of unsupported quarters. Allow space
for the old and new copies and temporary query files. Previous snapshots
retain the old stored values until they expire. Keep a snapshot hold if
you need them for longer. Repeat after importing a legacy SEC copy.
