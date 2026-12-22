# Read receipts v2 and liquid membership v2

These changes affect the reader. The stored tables and the Core research
snapshot format stay at their existing versions. Recompute cached liquidity
memberships and any research derived from them with the updated reader.
See [the liquidity selection rule](../../../docs/methodology.md#the-liquid-universe).

## What a receipt cites

A change to any cited table's revision invalidates reuse even if the change is
outside the selected dates. A change to an unrelated table can leave
`same_rows()` true. An absent input has revision `None` until its first write.

| Read | Tables whose revisions determine the rows |
|---|---|
| Latest fundamentals | fundamentals, filings |
| Fundamentals at a date or an offset-aware timestamp | filings, financial_facts |
| Other availability lookups | The queried table and its declared lookup when applying a cutoff or collapsing fact versions |
| Issuer requested by ticker | Also security_attributes, securities and issuers |
| Ticker and session | Also security_attributes |
| Adjusted prices | Also adj_factors and security_attributes |
| Listed pools | Also security_attributes and securities |
| Liquid pool | Also security_attributes, trading_calendar and daily_bars |
| Market cap pool | Also security_attributes, securities, trading_calendar, daily_bars and shares_outstanding |

The requested dataset stays named in the receipt and freeze even when a
point-in-time reconstruction uses only the source tables. Dates and timestamps
use ISO text. A timestamp needs a UTC offset. Symbol and column sequences
are saved as lists. For deterministic order, keep the default `sort=True`.

## Replaying a paper

1. Keep the entire freeze, including `research.json`, `lake/` and `reads/`.
   Record the exact source checkout or wheels when creating the freeze.
2. Run `useq snapshot replay paper` with the package builds recorded under
   `receipts[].code`. Replay checks file digests, the snapshot number, reader
   versions, input revisions, schema, row order and values.
3. For an older receipt without a version field, use the original reader in
   an isolated environment. Its v1 dependency list may omit the filings
   lookup. Verify the saved rows there. To adopt v2, separately rerun the
   research with the new reader and save a new freeze. Keep the old one.
   A build marked `+edits` requires the original local changes as well.

Python `freeze` accepts a single `snapshot` for the whole freeze. Each read
takes `dataset` and an `options` mapping with `start`, `end`, `as_of`, `symbols`,
`columns`, `adjust`, `universe` and `sort` as applicable. A direct receipt can
fingerprint a Polars `where` expression. A freeze cannot replay one. Freeze
the unfiltered read and retain the filtering code with the research.
