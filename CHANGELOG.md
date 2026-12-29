# Changelog

## 1.1.0 (unreleased)

This release corrects derived U.S. history: returns across splits, spin-offs
and ticker handovers, share counts tied to the wrong company, and delistings
without a value. Follow the
[upgrade steps](https://github.com/rootSunc/USEquity/blob/main/contracts/migrations/README.md)
for an existing lake.

### Fixed

- **Ticker handovers.** Fourteen tickers another company took over overnight
  (such as GOLD, FOX, WES, AABA, HTZ and SAFE) now belong to two securities.
  False returns of up to −84% are gone and the earlier holders have delisting
  returns.
- **Late ticker changes.** About 350 renames the source dates late start on
  the new ticker's first session.
- **Bars without a security.** 231 tickers had bars no `security_id` covered,
  because a later change gave the ticker to someone else (such as PARA, CBS,
  CZR, COHR, BAM and ARNC). About 99,700 bars now belong to the security that
  traded, named by dated listings and CUSIPs; 181 bars nothing names are left.
  Eight tickers taken over a day late, such as TCF, start on the right session.
- **Tickers passed on twice.** A security that took a ticker and later left it
  no longer gives its earlier history to the ticker's next holder: GMHI now
  belongs to Luminar, not to the ETF that is LAZR today, and likewise behind
  SHOT, OIG, IVES, BTC and PTNT. Former tickers the reference list keeps
  without an end date (such as FMTO, PSJ and TSW) no longer cost a security its
  FIGI as identifier. The next weekly identity refresh applies both.
- **Securities without a name.** About 35 securities that had left their ticker
  (such as AKTS, SPWR, OPI, NINE and VRM, renamed in bankruptcy, and the first
  VXX and JJC notes) have the name, type, CIK and FIGI the dated directory gave
  them. Those with a FIGI no other security has are now identified by it, and
  `security_aliases` keeps the earlier identifier. Luminar no longer has its
  shell's name, and the companies that shared HLTH and ISRL years apart are
  two securities each.
- **Alias dates.** `security_aliases.since` no longer moves to the day of each
  weekly identity refresh.
- **Wrong issuers.** About 50 ended securities (such as RTN, AET, BCR, VRX and
  DISCA) carried the CIK of a registrant that had stopped reporting. They now
  have the one that reported while they traded; `vendor_cik` keeps the other.
- **Weekly identity refresh.** It no longer stops with `Overlapping owners`
  after a ticker handover.
- **Spin-offs and exchanges.** `corporate_actions` gains 13 distributions, four
  share exchanges and nine liquidating payments read from filings. A new
  ticker's frozen earlier close no longer prices the shares received, and a
  consolidation on a spin-off's day is recognized. Terms added in a release
  now reach stored actions at the next sync.
- **Official closes.** `daily_bars.close` keeps the last sale when the official
  close lies more than about 20% outside the day's trades (Sabre's $0.50 on
  2020-03-20).
- **Share counts.** A cover that names another company's ticker no longer ties
  its count to that company (`symbol_of_other_issuer`), and `unit_error`
  catches first reports in the hundreds of billions and the 1 to 1,000 shares
  a parent holds. Market values above $10 trillion are gone.
- **Delistings.** Securities the source calls inactive without a date now have a
  `delisting` event and a `delisting_return` or `delisting_return_missing`.
- **Merger proceeds.** About 270 mergers and ticker changes read from filings
  (such as Raytheon, Celgene, Aetna, Anadarko and Time Warner Cable) now value
  the last bar. Where a contingent value right that never traded came with cash,
  the value is the cash or the last close, whichever is higher. A merger without
  terms or a price for its shares takes the last close. The last two are flagged
  `delisting_return_estimated`.

### Added

- `returns` marks `missing_spin_off_price` where shares received have no price.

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
