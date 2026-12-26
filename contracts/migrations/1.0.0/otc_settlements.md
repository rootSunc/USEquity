# Separate noncash distributions from cash proceeds

Schema 2 keeps the existing columns and keys. Read `outcome` before using
`proceeds`. For `property_estimate` the amount is the estimated USD value
of delivered property per predecessor share at emergence. Exclude these
rows from cash flow totals. Existing cash and stock outcomes keep their
units. The notice can coincide with a frozen last bar after the OTC move.
A trade during that overlap prevents the return calculation.

Import reviewed packages with their complete notice histories, issue
documents, issuer valuations and supporting exhibits. Retain the review
and document hashes for replay. Recompute returns after import. There
is no automatic conversion of legacy cancellations into property estimates.
