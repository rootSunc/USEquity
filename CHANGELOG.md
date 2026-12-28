# Changelog

## 1.0.0

First stable release of **USEquity** — an open-source, local DuckDB/DuckLake
data lake for U.S. equity research, backtesting, and AI agents. This release
publishes three coordinated `1.0.0` packages: `usequity`, `usequity-yahoo`,
and `openbb-usequity`.

### Quick start without API keys

- Run `uvx --from usequity useq demo` (or `pip install usequity && useq demo --open`)
  to build a self-contained sample lake, compare equal-weight returns with and
  without delisting payouts, and explore the local Web Console.
- Walk through the Python and DuckDB SQL APIs interactively in
  [examples/quickstart.ipynb](https://github.com/rootSunc/USEquity/blob/main/examples/quickstart.ipynb)
  or the [sample studies](https://github.com/rootSunc/USEquity/blob/main/examples/README.md).
- Fetch ad-hoc split-adjusted daily bars without building a lake via
  `usequity.bars("AAPL", start="2024-01-01", adjust="split", lake=False)`, or
  sync a zero-key watchlist with [`usequity-yahoo`](https://github.com/rootSunc/USEquity/blob/main/plugins/yahoo/README.md).

### Build and query a local lake (33 datasets)

- Run `useq init` to create a lake and `useq sync` to update it. Use
  `useq status` to identify missing sessions and `useq readiness report`
  to check when data became available.
- Track securities across ticker changes and delistings under one stable
  `security_id`, with historical universes (`listed_common`, `listed_etf`,
  `liquid`, `market_cap`).
- Adjust `daily_bars` in Python, CLI, realtime bars, and MCP with
  `adjust="split"` (alias `"qfq"` / `"forward"`), `adjust="backward"`
  (alias `"hfq"`), or `adjust="total_return"`.
- Compute CRSP-style total returns in `returns`, accounting for cash
  dividends, spin-offs, and delisting proceeds. The optional
  `otc_settlements` table records reviewed outcomes after an OTC transfer.
- Query point-in-time SEC EDGAR filings, Form 4 insider transactions,
  Form 13F institutional holdings, FINRA short volume/interest, SEC CNS
  fails-to-deliver, and U.S. Treasury rates from Python or DuckDB SQL.
- Read selected US GAAP and IFRS concepts in `fundamentals` using `as_of`
  to restrict results by exact EDGAR acceptance time. Monetary values must
  be reported in USD, and Python and SQL share the same filing cutoffs.
- Measure advances, declines, and 52-week total-return highs and lows with
  `market_breadth`, and compute market caps and trailing ratios with
  `valuation_metrics` (share unit checks and class mappings use earlier
  filings only; unknown acceptance times are skipped).
- Load VIX, the high-yield spread, and the effective federal funds rate
  from FRED with `macro_indicators`. The CSVs lack publication times and
  revision history, so this table rejects `as_of`. The high-yield spread
  download covers the most recent three years.
- Freeze and verify research results with `useq snapshot create` and
  `useq snapshot replay`.

### AI agents (MCP), live quotes, and integrations

- Serve any local lake to Claude Desktop, Cursor, Claude Code, or other
  MCP clients via `useq mcp` (read-only stdio) with built-in guardrails:
  explicit price-adjustment rules, mandatory `as_of` cutoffs for SEC
  fundamentals, honest `total`/`truncated` pagination, and `SELECT`-only
  DuckDB SQL locked to `data/`.
- Fetch current quotes and intraday bars with `useq quote`, or append a
  provisional live bar via `usequity.bars(..., include_now=True)`.
- Read stored USEquity daily bars inside OpenBB with [`openbb-usequity`](https://github.com/rootSunc/USEquity/blob/main/plugins/openbb/README.md).

### Inspect data and operations

- Open **Operations** in `useq serve` to review syncs, retries, repairs,
  coverage, and the latest `useq check`. Troubleshooting guides work offline.
- Run `useq sec verify` before importing a prebuilt SEC copy with
  `useq sec import`. Use the optional
  [cross-source monitor](https://github.com/rootSunc/USEquity/blob/main/docs/en/operations/cross-source-monitor.md)
  to compare prices and trades across vendors.
- See the [methodology](https://github.com/rootSunc/USEquity/blob/main/docs/methodology.md)
  for coverage limits and the
  [data contract](https://github.com/rootSunc/USEquity/blob/main/contracts/v1.0.0.json)
  for columns, keys, and read rules.

### Existing development lakes

New lakes need no migration. If you used a development build, follow the
[migration guide](https://github.com/rootSunc/USEquity/blob/main/contracts/migrations/README.md)
before refreshing derived tables. Keep the original packages for replaying
saved studies.

**On Windows, keep the lake in its original directory.** Moving or renaming
the directory breaks file references. Cleaning up a copy can delete files
from the original lake.
