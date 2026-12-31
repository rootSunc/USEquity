# Refresh net income

Some filings state profit including minority interests (`ProfitLoss`) and no
net income. `net_income` for them is now that profit less the minority's
share. The rule applies when the filing gives the share for the same period,
or has no minority interest at all. Otherwise `net_income` stays missing.

Columns, keys and values already stored do not change. The new rows have
`concept = 'ProfitLoss'`. Run `useq repair --fundamentals` to add them to an
existing lake offline, then `useq sync` to rebuild
[valuations](valuation_metrics.md). `net_income_ttm` and `pe_ttm` gain values
and may move to more recent quarters.
