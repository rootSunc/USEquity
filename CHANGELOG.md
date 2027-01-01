# Changelog

## [Unreleased]

## [1.3.0] — 2027-01-02 · Ready-made MCP setup for common clients, and steadier daily updates

### Added

- **`useq mcp --print-config <client>`.** Prints ready-to-paste MCP setup commands or JSON snippets (with resolved lake paths) for `claude-code`, `codex`, `claude-desktop`, `cursor`, `gemini`, `windsurf`, and `vscode`.
- The README and its return charts are now available in Traditional Chinese,
  Korean, German, and Brazilian Portuguese. Each version links to the other eight.

### Changed

- The README, documentation site, and `useq serve` console now use a blue stock exchange icon.
  It also appears in the architecture diagrams, console demos, browser tabs and home screen shortcuts.
- **Organized `useq --help` sections.** Grouped `sync`, `check`, `demo`, `mcp`, `quote`, `serve`, `snapshot`, `sec`, `mark-lost`, and `readiness` under their respective workflow sections instead of leaving them in `Other`.
- **Historical insider XML retries no longer mark daily sync degraded.** `insider history` still records retry status on its own step and `xml_retry` reason on the run, while a clean current-day sync stays `success`.
- **Calibrated cross-source 15:42 minute volume alerting.** Routine 1-share TRF (`D`) odd-lot prints and minor sub-round-lot odd-lot deltas (< 100 shares and ≤ 0.5% of minute bar volume) remain recorded in `differences` without raising an `alert`; price divergences, OHLC mismatches, missing bars, negative deltas, and material volume gaps still alert.

- SQL queries in `useq serve` and the MCP `run_sql` tool now share the engine's read-only
  limits, which also refuse DuckDB community extensions. This needs `equitylake-core` 0.5.1.

### Fixed

- **`useq doctor` dependency verification.** `useq doctor` now fails when an installed core package violates `usequity`'s declared version requirement, and warns when editable package metadata lags behind the source version.
- **Treasury rates at New Year.** The last days of December are now stored even though the
  Treasury has no file for the new year yet. The daily update no longer fails on the missing
  file unless it is still absent the morning after the year's first session.
- **Insider history retries.** Filings that fail to download are again recorded in
  `logs/insider-retries.json` and wait before the next attempt. Once the list had been
  emptied, later failures were not recorded and were asked again in every run.

## [1.2.0] — 2027-01-01 · A research page in the web console, and SEC updates that no longer stall on one file

### Added

- **Research Studio in `useq serve`.** Added a read-only `/explore` tab to the local Web Console for searching active and delisted securities, inspecting full ticker lineage and reused-ticker collision isolation (e.g., `FB` → `META`), plotting interactive total-return / split-adjusted / raw close charts with CRSP delisting return callouts, time-traveling point-in-time SEC fundamentals with `as_of`, and running sandboxed `SELECT`-only DuckDB SQL queries directly in the browser.

### Changed

- **Unified Web Console UI and UX.** Harmonized all `useq serve` views (`Explore`, `Overview`, `Dataset`, `Runs`, `Checks`, and `Operations`) under a cohesive emerald-slate light/dark design system, masked home directory paths to `~/...` in the header, added dataset search and category filters on Overview, and made long dataset methodology descriptions collapsible with inline code formatting.
- **README showcase and product visuals.** Restructured the English and localized READMEs with a live product-tour GIF, a real 2016–2025 US equity survivorship-bias chart, a 2×2 Research Studio screenshot gallery, and updated architecture and MCP guardrail diagrams.
- **GitHub release notes.** Paragraphs and list items now wrap to fit the screen.

### Fixed

- **Financials rebuild on a full lake.** `useq repair --fundamentals` now
  works through the issuers in shares. On a lake with every issuer it could
  exceed the memory limit on macOS and stop without writing.
- **Unreadable report files.** One report file SEC refuses no longer holds
  back that day's filings and every later day. The day is stored, and daily
  runs ask for the file again for seven days. `useq repair --filing-facts`
  goes on past such a file and lists how many are left.

## [1.1.0] — 2027-01-01 · Corrected historical returns, identities and valuations, with a daily release manifest

USEquity 1.1.0 corrects historical returns, security identities and
valuations. These corrections can change backtest results and membership
in the `market_cap` universe. Follow the
[migration guide](https://github.com/rootSunc/USEquity/blob/main/contracts/migrations/README.md)
before refreshing an existing lake.

### Added

- **Reports missing from SEC's companyfacts.** Daily updates now read the
  filing's own XBRL file when companyfacts omits a 10-Q, 10-K, 20-F or
  40-F. For reports already in the lake, run
  `useq repair --filing-facts SINCE`.
- **Daily release manifest.** After a successful manual sync or the final
  scheduled check, `useq sync` writes `meta/latest_release.json` for the
  latest settled session. The file ties the session date, dataset
  revisions, rule versions (`data_versions`) and quality checks to one
  snapshot. Before using it, confirm the expected `session_date` and check
  that `quality_gate_ok` is true. See `quality_issues` for any failures.
  Only the tables a closing read needs are checked, and `release_id` stays
  the same while they do. This needs `equitylake-core` 0.5. Cleanup
  keeps the snapshot the file names until a newer release replaces it.
  `usequity.query.release.data_versions()` gives the rule versions of this install;
  a higher one in the file means newer rules wrote the lake.
- **Liquid common stocks.** Use `universe="liquid_common"` in Python or
  `liquid_common_members()` in DuckDB SQL to select up to 1,000 common
  stocks by dollar volume over the previous 21 trading sessions. ETFs
  and ADRs are excluded. The existing `liquid` universe is unchanged.
- **Historical queries.** In `lake.load()` and `lake.scan()`, use
  `versions=True` with `as_of` to retain all available versions of a fact.
  Use `lake.load("security_attributes", on="2024-01-02")` to select the
  records in effect that day. Datasets without intervals reject `on`.
  `lake.resolve_security_ids()` maps earlier identifiers to their canonical
  IDs at a chosen snapshot and raises an error if that snapshot is unavailable.
- **Price adjustments.** `adjust="split_only"` applies split and spin-off
  factors on the first bar's scale without reinvesting cash dividends.
  `adjust="split"` still uses the last bar's scale. Set `strict_adjust=True`
  in Python to raise an error when an adjustment factor is missing.
- **Unpriced spin-offs.** The `missing_spin_off_price` flag in `returns`
  identifies rows where `ret` omits the value of shares received.

### Changed

- **Point-in-time reads.** Passing `as_of` without `symbols` now raises
  an error for datasets that lack availability times. With `symbols`,
  `as_of` can still identify who held a ticker on that date.
- **Operations and documentation.** The redesigned Operations dashboard
  shows the target session, snapshot, latest sync, write queue and data
  readiness together. It warns when a refresh fails and continues to show
  the last available status. The documentation catalog links each dataset
  to its field definitions and research notes.
- **Large lakes.** The identity refresh reads daily bars once. Adjusted
  queries for small groups of securities can limit factor reads to their
  current and historical tickers. Valuations rebuild month by month and
  publish in a single snapshot.
- **Runtime.** USEquity and the Yahoo plugin support
  `equitylake-core>=0.5.0,<0.6`, which the daily release manifests need.
  On macOS, queued writes across local lakes run one at a time and may
  wait for memory pressure to ease.
- **Release notes.** GitHub release titles now summarize the main change.
  Links to guides and contracts in the notes open the files for that release.
- **Safer timer upgrades.** `useq schedule install` first checks that the new
  install can read the lake. If the system scheduler refuses the new timer,
  the previous one goes back in. This needs `equitylake-core` 0.5.
  `useq schedule check` runs the same read check by hand.

### Fixed

- **Installation.** The locked environment installs Core from PyPI. Both the
  wheel and source distribution include the daily release module and the
  migration notes for `receipts` and `valuation_metrics`. The source
  distribution also includes the survivorship bias example.
- **Net income.** Companies that report only profit including minority
  interests, such as AVGO, AMT and MNST, now have `net_income`: that profit
  less the minority's share. It stays missing when a filing does not settle
  the share. `net_income_ttm` and `pe_ttm` gain values, and no longer stop at
  an old annual report when a filer changed concepts. For an existing lake,
  run `useq repair --fundamentals`, then `useq sync`.
- **Historical valuations.** `valuation_metrics` uses the session's actual
  close, including early closes, to decide when a filing becomes available.
  Same-day filings are ordered by EDGAR acceptance time. Issuer market
  caps stop counting an unlisted share class when a subsequent valid
  filing shows it is gone.
- **Universe membership and identifiers.** `lake.universe_members()` clips
  membership intervals to the requested dates and resolves aliases.
  Reads by security accept `security_id` in `columns` without duplicating it.
- **Ticker handovers.** Fourteen overnight ticker changes, including GOLD,
  FOX, WES, AABA, HTZ and SAFE, now separate the two securities. This removes
  spurious losses of up to 84% and lets the earlier holder record a delisting
  return. A new holder's return history starts with its first traded bar.
- **Late ticker changes.** About 350 renames now take effect on the first
  session under the new ticker, correcting dates reported late by the source.
- **Bars without a security.** Dated listings and CUSIPs now identify the
  owners of about 99,700 bars across 231 reused tickers, including PARA,
  CBS, CZR, COHR, BAM and ARNC. Of the bars reviewed, 181 remain unresolved.
  Eight handovers, including TCF, now start a session earlier.
- **Repeated ticker changes.** GMHI's history stays with Luminar after
  another security takes over LAZR. The same fix applies to SHOT, OIG,
  IVES, BTC and PTNT. If the reference list omits the end date of a former
  ticker such as FMTO, PSJ or TSW, the security can still use its
  FIGI as identifier. The next weekly identity refresh applies both.
- **Former holders of a reused ticker.** They stay a security of their own when
  the later holder is delisted or renamed too: CA, EV, PX, KEM, LMNX, INST and
  about 15 more no longer share an identifier with a later company or fund. A
  change of the last week that the reference list does not have yet no longer
  gives the old ticker's history to another security.
- **FIGIs after a ticker change.** A security whose FIGI came from OpenFIGI
  keeps it when its ticker changes. The weekly refresh after the change could
  lose it, which gave CSTE, AFJK and ASPC new identifiers and separated RACC
  from OAKH and CCHH from FDVS. The next refresh restores them.
- **A reused ticker listed with the last holder's CIK.** The former holder keeps
  its FIGI and delisting date. The reference list gives the new IPXXU the CIK
  of the old one, which replaced the old unit's record.
- **First day under a new ticker.** Eight securities, including OAKH, AATD, TLRA
  and GLIBK, now own the bar of the day they changed ticker. It had no owner
  when the reference list dated the old ticker's end on that same day.
- **Securities without a name.** About 35 securities that had left their ticker
  (such as AKTS, SPWR, OPI, NINE and VRM, renamed in bankruptcy, and the first
  VXX and JJC notes) have the name, type, CIK and FIGI the dated directory gave
  them. Those with a FIGI no other security has are now identified by it, and
  `security_aliases` keeps the earlier identifier. Luminar no longer has its
  shell's name, and the companies that shared HLTH and ISRL years apart are
  two securities each. Granite's GRP.U, whose FIGI changed while it was listed,
  is one security again and continues as GREXF.
- **Alias dates.** `security_aliases.since` no longer moves to the day of each
  weekly identity refresh.
- **Wrong issuers.** About 50 ended securities (such as RTN, AET, BCR, VRX and
  DISCA) carried the CIK of a registrant that had stopped reporting. They now
  have the one that reported while they traded; `vendor_cik` keeps the other.
- **Exchanges into the same ticker.** `delisting_return` prices them on the new
  shares' first bar (NORW), and takes the last close where the source reports a
  separation as a merger too (LAC).
- **Mergers reported in several rows.** `delisting_return` took one row alone
  where the source gives a merger's cash and shares in several, up to 99% too
  low (ANH, MMP, DO, TRTN). It now counts all of what holders got. Where they
  chose between cash and shares (such as PARA, FG, POPE and VMW) it takes the
  choice the last close prices, flagged `delisting_return_estimated`. SUPN is
  priced after its acquirer's special dividend, which its holders did not get.
- **Mergers reported in part.** `delisting_return` now counts closing dividends
  and second companies' shares the source leaves out (MDP, CDR, GLOP, NGHC,
  STAY, CHNG, BRG, LVGO, AUY, GDEN), and prices HR and NFBK on the shares
  holders got. Terms no filing confirms that are more than 25% from the last
  close, such as a warrant's redemption price (CPTNW was up 46,518%), give way
  to that close, flagged `delisting_return_estimated`.
- **Weekly identity refresh.** It no longer stops with `Overlapping owners`
  after a ticker handover.
- **Spin-offs and exchanges.** `corporate_actions` gains 13 distributions, four
  share exchanges and nine liquidating payments read from filings. A new
  ticker's frozen earlier close no longer prices the shares received, and a
  consolidation on a spin-off's day is recognized. Terms added in a release
  now reach stored actions at the next sync.
- **Official closes.** On days with sufficient trading volume,
  `daily_bars.close` uses the last sale if the official close falls more
  than about 20% outside the trading range. `official_closes` retains the
  reported price, including Sabre's $0.50 on 2020-03-20.
- **Share counts.** A filing that names another company's ticker no longer
  assigns its shares to that company (`symbol_of_other_issuer`). The
  `unit_error` flag catches implausible first reports above 50 billion
  shares and small counts held by a parent company. Valuations use the
  last eligible count if one is available.
- **Delistings.** For inactive securities with a last bar but no reported
  delisting date, `security_events` dates the delisting one day after that
  bar. The source field `securities.delist_date` stays empty. The last bar
  carries either a `delisting_return` or the `delisting_return_missing` flag.
- **Merger proceeds.** Delisting returns now use filing terms for about
  270 mergers and ticker changes, including Raytheon, Celgene, Aetna,
  Anadarko and Time Warner Cable.
  For cash plus an untraded contingent value right, the estimate uses
  the higher of the cash payment and the last close. If merger terms or
  a share price are unavailable, the last close can serve as an estimate.
  Both cases carry `delisting_return_estimated`.

### Upgrading from 1.0.0

Pause scheduled updates and record the current snapshot with `useq status`.
Preview repairs with `useq upgrade`, then run `useq upgrade --apply` and
`useq sync`. Allow space for a second copy of the affected tables. New
lakes record their creation version and skip repairs for earlier releases.

Then run `useq repair --fundamentals` for the net income correction. To add
reports missing from SEC's companyfacts, run `useq repair --filing-facts
2026-01-01`; it reads one file per report and can be stopped and run again.
Finish with `useq sync` to rebuild valuations.

Dataset columns and keys are unchanged. Reader version 6 adds the new
universe without changing the receipt format. To reproduce an earlier
study, keep its snapshot and the package versions listed in its receipt.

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
