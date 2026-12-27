# Replay a saved study

Keep the entire study directory, including `research.json`, `lake/` and
`reads/`. Save the exact packages and any local code changes you used.

1. Install the package versions recorded under `receipts[].code` in an
   isolated environment. A version marked `+edits` also needs the original
   local changes.
2. Run `useq snapshot replay paper`, replacing `paper` with the study
   directory. Replay checks the saved data, row order and values.
3. For an older study, first verify it with the original packages.
   To compare with the current release, rerun the analysis and save it
   in a separate directory. Recompute any cached `liquid` memberships
   to account for ticker changes.

Recompute cached `market_cap` memberships after upgrading. Stock splits
can change the rankings even if the share counts in the original filings
are unchanged. Check that `adj_factors` is up to date. For a historical
selection, use filings available before the selection day.

## Save a filtered query

Python's `freeze` accepts one `snapshot` for the whole study. For each read,
set `dataset` and provide an `options` mapping with the applicable `start`,
`end`, `as_of`, `symbols`, `columns`, `adjust`, `universe` and `sort` values.
Use timestamps with a UTC offset. Keep `sort=True` for consistent ordering.

A saved study cannot replay a Polars `where` expression. Save the unfiltered
read and keep the filtering code with the study.

Reader version 4 adds the optional `otc_settlements_as_of` macro and changes
the SQL fingerprint. Its availability filter uses the publication date of
the supporting evidence. The returns table still attributes the retrospective
outcome to the last exchange bar.

Reader version 5 excludes share counts without an acceptance time from
market-cap rankings in both Python and SQL. It also rejects `as_of` on
`macro_indicators`. Use `end` only for an observation-date range. A research
question about what was known at the time needs a dated vintage.
