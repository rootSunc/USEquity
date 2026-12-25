# USEquity

**A US equity research database you build and keep on your own machine, from free sources.**

USEquity fetches daily prices, corporate actions, security identity and SEC filings into a
local data lake ([DuckLake](https://ducklake.select/) catalog, Parquet files), keeps it up to
date every day, and serves it to Python, SQL and the command line. It retains delisted
securities and ticker changes where the sources identify them. Unresolved identities and
incomplete terminal values can still bias a study.

[中文说明](README.zh-CN.md) · [Quickstart](docs/en/getting-started/quickstart.md) · [Operations](docs/en/operations/runbook.md) · [Build the documentation](#local-documentation)

- **Whole US market, daily, from 2016:** common stocks, ADRs, ETFs and closed-end funds listed
  on NMS exchanges.
- **Security identity** — a resolved ticker row carries a `security_id` that stays
  with the security through renames and ticker reuse. It is the share-class FIGI where one
  exists, so two people's lakes agree on it.
- **Point in time:** SEC data is read as of a date or an exact EDGAR acceptance time;
  historical identity and asset type can reflect later reference data.
- **Reproducible:** every write is a snapshot; read any kept snapshot again, and check the lake
  with `useq check`.
- **Built on [EquityLake Core](https://pypi.org/project/equitylake-core/)**, the engine
  [CNEquity](https://github.com/rootSunc/CNEquity) uses for China A-shares.

## Datasets

| Dataset | What it holds |
|---|---|
| `trading_calendar` | Regular sessions, open and close times, early closes |
| `securities`, `security_attributes`, `security_aliases` | Every security the lake knows of, the tickers it traded under and when, and the identifiers it used before |
| `security_events` | Listings, renames and delistings, with the delisting reason read from SEC filings (merger, bankruptcy, exchange removal, SPAC liquidation, ...) |
| `daily_bars` | Unadjusted daily bars under the ticker of the day; `close` is the listing exchange's official close where known, `last` the last sale |
| `official_closes` | The official close of each session (official-close print, else closing auction) |
| `corporate_actions`, `adj_factors` | Splits, dividends, spin-offs, mergers, rights, worthless removals; price, share and dividend factors per ex-date |
| `returns` | Daily total and price returns (like CRSP's RET and RETX) and delisting returns |
| `issuers`, `filings`, `financial_facts`, `fundamentals` | SEC registrants, every filing with its acceptance time, XBRL facts, and standard items (revenue, net income, assets, ...) |
| `industry_classification` | Each issuer's SEC industry code (SIC) over time; SEC gives only the current one, so the history grows from the day the lake starts |
| `filing_events`, `earnings_announcements` | Every Form 8-K item as an event (earnings, bankruptcy, auditor change, restatement warning, officer change, ...); earnings releases with their acceptance time, before or after the session, and the session the market could react in |
| `cover_pages`, `shares_outstanding` | Shares outstanding from filing cover pages, by share class, tied to securities |
| `insider_transactions`, `insider_owners`, `insider_footnotes` | Forms 3, 4 and 5: every insider purchase, sale, grant and exercise since 2006 (XML from mid-2003), who filed it, and the footnote texts |
| `institutional_holdings`, `institutional_reports` | Form 13F: what each institutional manager held at each quarter end since 2013, by CUSIP |
| `fails_to_deliver`, `security_cusips` | Fails to deliver by day since 2009-07, and the security each CUSIP names (to join 13F holdings) |
| `short_volume`, `short_interest` | FINRA daily off-exchange short sale volume since 2016, and short interest twice a month since 2017-12 |
| `treasury_rates` | The Treasury's daily par yield curve since 1990, 1-month to 30-year: the risk-free rate |

Each dataset's description says what its rows and columns mean
(`open_lake().registry["returns"].description`). Research notes — what a row
means, when it could be known, and the gaps that follow from the sources —
are in [docs/methodology.md](docs/methodology.md). Not stored: pre- and post-market, intraday bars, OTC, options.
Current prices are asked for when wanted and never stored (see [Quotes](#quotes)).

Known limits of the sources, not of a particular lake:

- Delisting returns are incomplete. A last bar with no known holder value
  keeps `delisting_return` empty and flagged `delisting_return_missing`.
  Whole-lake `useq check` and the console separate events without a last trade from
  terminal values without an estimate flag, estimates and missing values.
  See `quality` in `logs/verify.json` for counts by year and type, including unresolved bars,
  other listing types, share counts and insider filing visibility.
- Whole-lake checks also save `replay` by source, table and day for the last five
  Alpaca sessions and recent action ex-dates. Coverage (`replayed`, `partial`,
  `missing`, `not_required`) is separate from the comparison verdict. Only an
  explicit close backfill excuses absent trades. The latest complete action
  window supersedes earlier announcements. The console and `useq status`
  compare the checked snapshot with the live one each time.
- Foreign filers (20-F, 40-F) often leave share-count gaps: annual covers
  refresh later than quarterly ones, and a count that cannot be tied to a
  listed class stays unassigned.
- SIC history starts on the day the lake began following the issuer. SEC
  publishes only the current code.

Each dataset's columns, key and read semantics are generated from its
`spec.py` into [`contracts/`](contracts/v0.2.0.json), with a
`schema_version`. Changing a column, a key, or how a read is interpreted
raises that version; see [`contracts/migrations/`](contracts/migrations/README.md).

## Install

Python 3.11 or later and [uv](https://docs.astral.sh/uv/). From a clone of this repository:

```sh
uv sync --locked
uv run useq doctor
```

`doctor` checks the install, the settings, the lake and the scheduled job, one line each.
The same commands also run as `usequity`, the old name.

## Sources and keys

| Source | What it fills | Key |
|---|---|---|
| [SEC EDGAR](https://www.sec.gov/edgar) | Issuers, filings, XBRL facts, shares outstanding | None: a name and contact address (`SEC_USER_AGENT`) |
| [Alpaca](https://alpaca.markets/) | Daily bars, official closes, spin-offs and mergers, renames | Free account |
| [Massive](https://massive.com/) | Which tickers traded each day, a second opinion on prices, splits and dividends, the reference list | Free account |
| [OpenFIGI](https://www.openfigi.com/api) | FIGIs for securities the reference list has none for | Optional; free, makes the first fill minutes instead of an hour |
| [U.S. Treasury](https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics) | The daily par yield curve | None |

With only `SEC_USER_AGENT` you get the whole SEC side and the Treasury rates. Prices need the free Alpaca and
Massive keys. Copy `configs/credentials.example.toml` to `~/.config/usequity/credentials.toml`,
`chmod 600` it and fill it in, or set the environment variables it names (they win).
`useq sources` shows which source fills which role and what is missing without one.

A table comes from one source: adding a key that changes a table's source makes `sync` say
so, and `useq sync --start 2016-01-01 --replace` swaps the whole table in one snapshot.

## First bars, no lake

```python
import usequity

bars = usequity.bars("AAPL", start="2024-01-01")
```

With a lake, this reads the lake's daily bars. With no lake, it fetches Yahoo's
chart for today's ticker, caches it under `~/.cache/usequity/bars`, and returns
unadjusted prices. Yahoo is unofficial, has no delisted history, and keys
history by today's ticker. Build a lake to include historical tickers and delistings.

## Use

```sh
uv run useq init                 # an empty lake in ~/usequity (or --root, or $USEQUITY_ROOT)
uv run useq sync                 # bring every dataset up to date
uv run useq sync --start 2016-01-01       # daily bars since 2016, a month at a time
uv run useq sync --official-closes --start 2016-01-04
uv run useq status               # what each dataset holds and what it still owes
uv run useq serve --open         # local read-only console, including Operations
uv run useq schedule install     # run sync every day at 06:30 New York time
```

Before queuing the daily update, the timer checks DNS for the configured market data,
SEC, FINRA and Treasury hosts. It waits during a total outage or when macOS reports
a closed lid that requires sleep. After five minutes of partial availability it lets
healthy sources proceed. The macOS worker prevents idle sleep while running. Closing
the lid can still interrupt the network. A failed scheduled run with a resolver or
network-unreachable error can retry twice that New York day, after 10 and 30 minutes.
Each attempt keeps its own result. See `logs/schedule.json` for pending work and
`logs/update.log` for the cause.

After the final scheduled attempt, the worker runs one whole-lake check and saves
`logs/verify.json`. The check has its own run record and leaves the sync exit code
unchanged. After manual writes, use `useq check` to refresh the report.

Daily SEC checks include filings disseminated after their filing date. An unresolved
issuer and accession pair leaves the index day open.

The optional [cross-source monitor](docs/cross-source-monitor.md) checks daily price differences, the opening minutes and 15:42 SIP volume after sync.

The first `sync` with SEC configured downloads SEC's two nightly bulk files (about 3 GB,
deleted afterwards); after that it asks only for the issuers that filed that day. Every
source's raw answers are kept under the lake's `raw/`.

Commands that write the lake (`sync`, `repair`, `clean`, `mark-lost --apply`, `upgrade --apply`,
`sec import`) take turns: one started while another write is running waits for it and says what
it waits for, instead of failing. `--detach` hands `sync` or `repair` to a background process and
returns at once; the scheduled sync runs the same way, and `status` lists what is queued and
running.

When a source can no longer serve some days (it dropped them for good), `useq mark-lost
<dataset> --start … --end … --reason "…" --apply` records that, so they are not asked for again
and `status`, the whole-lake `check` and the console show why. Later rows still count.
Use `--withdraw --apply` to reopen the cell. The window selects whole sessions (bars, closes,
short volume), months (short interest, fails) or quarters (insider and 13F tables).
A shared SEC package touching a lost quarter waits for withdrawal on both tables. Listings may
still be queried. Use ordinary sync for file history, and `sync --start` for price history.
Overlapping adjusted watchlist reads and price source switches with active exclusions are refused.

`update`, `backfill` and `verify` are now `sync`, `sync --start` and `check`; the old names still
work, with a note, until the next release.

A prebuilt copy of the SEC datasets skips that first fill: `useq sec import <folder or URL>`
loads one into a new lake in a few minutes, checking every file's SHA-256, and `sync` goes on
from the copy's last day. `useq sec export <folder>` makes one from a lake, with a manifest
and a dataset card ready to upload to Hugging Face. A copy holds SEC data only and is refused
once it is more than 30 days old. Run `useq sec verify <folder or URL>` to check the
five-table inventory, file hashes, sizes, columns, sources and row counts without writing a
lake. Use a trusted manifest. A hash checks the file against that manifest only.

### Read

```python
from usequity import open_lake

lake = open_lake()
bars = lake.load("daily_bars", symbols=["META"], start="2020-01-01", adjust="total_return")
lake.load("fundamentals", symbols=["AAPL"], as_of="2024-03-01")
lake.load("fundamentals", symbols=["AAPL"], as_of="2024-05-02T16:00:00-04:00")
lake.load("returns", start="2024-01-01", universe="market_cap")
lake.load("daily_bars", snapshot=917)   # the lake as it was at a kept snapshot
lake.scan("daily_bars", symbols=["AAPL"], start="2020-01-01").collect()  # same rows as load
```

A paper or a backtest can cite a freeze: `useq snapshot create --dataset daily_bars --out paper`
copies the lake at the current snapshot and stores each read's receipt. `useq snapshot replay paper`
checks the recorded environment, then verifies each read against its saved rows and schema.

`rows, receipt = lake.load_with_receipt("fundamentals")` records the stored
fundamentals and the filing acceptance times used to choose the latest version.
A date or timestamp rebuilds that answer from filings and financial facts.
Compare receipts with `receipt.same_rows(other)` before reusing a result.
See [receipt versions and replay](contracts/migrations/0.2.0/receipts.md)
for supported arguments and how to reproduce a freeze with an older reader.

The examples in [`examples/`](examples/README.md) run on a sample lake:
momentum that keeps a name after it delists, earnings drift from the session
the market could react, and a portfolio with and without delisting returns.
`openbb-usequity` serves the same daily bars to OpenBB from the local lake.

- `symbols=["META"]` names a security: its rows from when it traded as FB are included, those
  of an earlier security that used META are not. Add `as_of` to name the holder on that day.
  Group by `security_id`, never by `symbol`.
- `adjust` adds `adj_*` columns beside the stored prices: `hfq` and `qfq` for splits,
  `total_return` for splits, cash dividends and spin-offs.
- `as_of` on SEC datasets keeps what was known by then; a timestamp with an offset uses EDGAR's
  acceptance time.
- `universe` keeps rows whose ticker was in a pool that day: `listed_common`, `listed_etf`,
  `liquid` (top 1,000 by security over the previous 21 sessions of dollar volume,
  mapped to the selection day’s regular ticker) or `market_cap`
  (top 1,000 common stocks by previous close times the share count filed before the day).

The same reads from the shell write a table, or a `.parquet` or `.csv` file:

```sh
uv run useq load daily_bars --symbols AAPL --start 2026-01-01 --adjust qfq
uv run useq query "SELECT symbol, count(*) FROM daily_bars GROUP BY 1 ORDER BY 2 DESC LIMIT 5"
```

`query` runs read-only DuckDB SQL; each dataset is a view of its stored rows at one snapshot.
Adjusted bars are table macros that return what `load` does:
`daily_bars_hfq`, `daily_bars_qfq` and `daily_bars_total_return(start_date, end_date,
symbols := ['AAPL'])`, for example
`SELECT * FROM daily_bars_qfq('2026-01-01', NULL, symbols := ['AAPL'])`.
Membership is `members('listed_common', start_date, end_date)` (also `listed_etf`,
`liquid`, `market_cap`), returning `entity`, `first` and `last`.

`useq mcp` serves the lake to an AI agent (Claude, Cursor and other MCP clients) over stdio,
as six read-only tools: `describe_lake`, `resolve_symbol`, `query_bars`, `query_fundamentals`,
`query_dataset` and `run_sql`. They need no network, and the SQL can read the lake's data files
and nothing else on the machine. Three more, `get_quote`, `get_market_snapshot` and
`get_intraday`, ask Alpaca for current prices (below). A client's configuration names the command:

```json
{"mcpServers": {"usequity": {"command": "uv", "args": ["run", "useq", "mcp"]}}}
```

### Quotes

```bash
uv run useq quote AAPL brk-b "Microsoft Corp"
uv run useq quote --board nasdaq --sort pct_change --top 20
uv run useq quote AAPL MSFT --watch 5
uv run useq quote SPY --intraday
```

```python
usequity.quote(["AAPL", "BRK.B"])            # a frame in the core's quote columns
usequity.realtime.market(board="etf", sort="volume", top=10)
usequity.intraday("AAPL")                     # the session's minute line, 04:00-20:00
usequity.bars("AAPL", start="2026-01-01", adjust="qfq", include_now=True)  # lake + today
```

Current prices come from Alpaca with the same key as the daily bars, and nothing is written to
the lake. The free plan has two feeds, each right about different things (measured 2026-12-18 on
the 1,500 most traded symbols). IEX is live but one venue: its close matched the official close
for 29% of symbols, and its volume was 3% of the market's. So during a session the last price is
IEX's and the rest comes from the lake. The full consolidated tape is 15 minutes behind: its
close matched 99.7%. It answers once nothing moves, or when asked with
`--source alpaca_delayed`, and its rows are marked `is_stale` while the session runs.
`prev_close` is the lake's official close of the session before, on today's price level: a
split going ex today is applied. It is left empty when the vendors disagree on the ratio.
Names, `total_mcap` and `security_id` come from the lake. Without a lake, tickers still work
and names do not.

`usequity.bars(..., include_now=True)` (and `query_bars` with `include_now` over MCP) reads the
lake's daily bars and adds the session the lake does not hold yet, from the consolidated tape:
`origin` is `realtime` on that row, and it is never written. Its adjustment factor is the last
bar's, stepped by a split or USD dividend going ex that day (`corporate_actions`), and
`adj_is_exact` is false on such a day until the lake has the session. Rebuilding 2026-12-18
from the tape matched the lake's own rows for 44 symbols in every adjustment, three reverse
splits and 40 dividends among them, except volumes up to 1.3% apart and one close 0.7% apart.

### Check

`useq check` checks the stored rows at one snapshot: keys stored once, every dataset's
rules, a digest of each table that does not depend on row order (two lakes with the same
digest hold the same rows), the invariants between datasets (one return per bar, at most one
delisting and one delisting return per security, every `security_id` known), and coverage.
It exits 1 when a check fails.

Rows are never silently fixed or invented. Missing data stays missing; a structurally broken
row (no key, high below low) is refused; anything else questionable is stored with a flag
(`cross_source_divergence`, `stale_prev`, ...) that each dataset declares. Corrections happen
only in derived tables, by written rules, and every corrected row says so: `adj_factors` counts
a split on the session the closes show it (`split_redated`) and infers a reverse split no
source records when the closes, volume and an 8-K item 5.03 agree (`split_inferred`; without
the 8-K only `suspected_unrecorded_split`); `returns` leaves empty the two returns of a print the
next bar takes back (`suspected_bad_print`) and marks a jump beside a change of name
(`suspected_reverse_merger`). Source tables are never rewritten, and `useq check` counts
each flag and the tenfold returns no flag explains.

### Measure data readiness

`useq readiness report` reads local arrivals, empty answers and run history for daily bars,
official closes and short volume. The first publication is a baseline. The report joins
publication snapshots to run starts. Normal starts fall between 06:30 and 06:35 New York
time the next calendar day. Early, late, historical and unknown starts appear separately.

```sh
useq readiness plan --start 2026-12-22
useq readiness probe --start 2026-12-22 --journal ~/survey/probes.sqlite
useq readiness report --journal ~/survey/probes.sqlite --trial 05:30
```

`plan` lists slots for sessions over 28 calendar days. To opt in, run `probe` every five
minutes with a fixed start date. The first ask rotates between 35, 65 and 95 minutes after
close. Later slots are 150 minutes after close, 21:00, 03:00 and 05:45 the next morning.
Each slot lasts ten minutes. Missed slots stay missing. Each table gets at most one request
per slot until its first success for that session. No requests follow the last slot.

Probes use the lake's source settings and pacing for SPY bars and closing trades from Alpaca
and the CNMS file from FINRA. A separate SQLite journal keeps only timing and outcomes.
Refusals, missing pages and absent closing prints give no lower bound. Nearest-rank p50 and
p90 measure first success per session across midnight (T and T+1). They bound availability
for the sample only. Keep 06:30 with fewer than 16 successful sessions, a span below 24 days,
a single success clock or no empty-to-success pair.

`--trial` replays historical steps that wrote rows, assuming an earlier ask can still be empty.
Compare replacing the daily clock with retaining the original retry. No command installs a
timer or changes sync.

## Configuration

Settings live in three places that never mix: the repository holds code; the lake's own
`lake.toml` says what this lake fetches (turn a source off, leave a role empty, list a
watchlist, limit SEC to it); credentials live only in the environment or the credentials file.
`useq config` prints where each is.

Each successful `sync` expires the snapshots no longer needed: every dataset keeps its five
newest revisions that were current in the last seven days. `useq clean` does the same by
hand (`--dry-run` to look first). A snapshot older than that can no longer be read. `useq upgrade` lists the
format migrations a lake owes after an upgrade; `--apply` backs the catalog up and runs them.

## Plugins

Other packages can add sources through the `usequity.plugins` entry point. The
[`usequity-yahoo`](plugins/yahoo/README.md) plugin fills a watchlist's daily bars, splits and
dividends from Yahoo Finance with no key. It is unofficial and keyed by today's tickers, so it
is not survivorship-bias free.

## Data terms

The [Apache 2.0 license](LICENSE) covers the code. Each provider sets its own
terms for market data. Keep API keys, raw responses, logs and populated lakes
out of version control. Check your data agreements before sharing a dataset
or using it in a commercial service. Use synthetic values in test fixtures.

## Local documentation

Build both languages and check links from the checkout. The English site is at
`/docs/` and Chinese at `/docs/zh/` when served alongside the console.

```sh
uv run --no-project --python 3.12 --with-requirements docs/requirements.txt python scripts/check_docs.py
uv run useq serve --docs-dir site --open
```

In the console, open **Operations** to check the New York schedule, queued writes,
session coverage and last checked snapshot. Troubleshooting works offline even
without `--docs-dir`. To read the site without a lake, run
`python -m http.server 8000 --bind 127.0.0.1 --directory site` after building.

## Development

```sh
sh scripts/check.sh
```

The same offline checks run locally and in CI on Linux, macOS and Windows: the lock file,
Ruff, a command-line run on a temporary lake, and the tests. No vendor key is needed: parsers
are tested against saved bodies with the vendors' field shapes and invented numbers.
Changes are listed in [CHANGELOG.md](CHANGELOG.md). How to contribute is in
[CONTRIBUTING.md](CONTRIBUTING.md).

## License

[Apache-2.0](LICENSE).
