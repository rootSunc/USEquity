# Changelog

## 1.0.0

This first release includes USEquity, the Yahoo Finance source and the
OpenBB provider. All three packages use version 1.0.0.

### Build and query a local lake

- Run `useq init` to create a lake and `useq sync` to update it. Use
  `useq status` to identify missing sessions and `useq readiness report`
  to check when data became available.
- Query stored prices, filings and quarterly fundamentals from Python or
  SQL. Use `as_of` to limit historical queries by filing acceptance time.
- Read selected US GAAP and IFRS concepts in `fundamentals`. Monetary values
  must be reported in USD. Python and SQL use the same filing cutoffs.
- Measure advances, declines and 52-week total-return highs and lows with
  `market_breadth`. Use `valuation_metrics` for market caps and trailing
  ratios. Share unit checks and class mappings use earlier filings only.
  Valuations and market-cap rankings skip unknown acceptance times.
- Load VIX, the high-yield spread and the effective federal funds rate
  from FRED with `macro_indicators`. The CSVs lack publication times and
  revision history, so this table rejects `as_of`. The high-yield spread
  download covers the most recent three years.
- Track securities through ticker changes and delistings. Daily returns
  account for cash dividends, spin-offs and merger proceeds. The optional
  `otc_settlements` table records reviewed outcomes after an OTC transfer.
- Try the [sample studies](https://github.com/rootSunc/USEquity/blob/main/examples/README.md) without vendor credentials.
  Save a study with `useq snapshot create` and check its results with
  `useq snapshot replay`.

### Inspect data and operations

- Open **Operations** in `useq serve` to review syncs, retries, repairs,
  coverage and the latest check. The troubleshooting guides work offline.
- Run `useq sec verify` before importing an SEC export. Use the optional
  [cross-source monitor](https://github.com/rootSunc/USEquity/blob/main/docs/en/operations/cross-source-monitor.md) to compare prices
  and trades across vendors.
- See the [methodology](https://github.com/rootSunc/USEquity/blob/main/docs/methodology.md) for coverage limits and the
  [data contract](https://github.com/rootSunc/USEquity/blob/main/contracts/v1.0.0.json) for columns, keys and read rules.

### Existing development lakes

New lakes need no migration. If you used a development build, follow the
[migration guide](https://github.com/rootSunc/USEquity/blob/main/contracts/migrations/README.md) before refreshing derived
tables. Keep the original packages for replaying saved studies.

**On Windows, keep the lake in its original directory.** Moving or renaming
the directory breaks file references. Cleaning up a copy can delete files
from the original lake.
