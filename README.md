# USEquity

[![CI](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml/badge.svg)](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](https://github.com/rootSunc/USEquity/blob/main/pyproject.toml)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-green)](https://github.com/rootSunc/USEquity/blob/main/LICENSE)

**English** · [简体中文](https://github.com/rootSunc/USEquity/blob/main/README.zh-CN.md) · [日本語](https://github.com/rootSunc/USEquity/blob/main/README.ja.md) · [Español](https://github.com/rootSunc/USEquity/blob/main/README.es.md) · [Français](https://github.com/rootSunc/USEquity/blob/main/README.fr.md)

**A local US equity database for point-in-time backtests.** Follow a stock across
ticker changes, account for delistings and query SEC filings as they became available.

USEquity stores daily prices, corporate actions and filings in local Parquet files
managed by [DuckLake](https://ducklake.select/). Query them with Python, SQL or the `useq` CLI.

[Run the sample](#run-the-sample) · [Connect data sources](#connect-data-sources) ·
[Historical queries](#historical-queries) · [Data coverage](#data-coverage) ·
[Operations](https://github.com/rootSunc/USEquity/blob/main/docs/en/operations/runbook.md)

## Run the sample

Four fictional stocks start January 2024 with **$10,000** split equally between them.
The portfolio rebalances daily. Using each stock's last close gives **$11,159**
(+11.59%). Including delisting returns leaves **$9,759** (−2.41%).

<picture>
  <source srcset="docs/assets/delisting-returns.svg" type="image/svg+xml">
  <img src="https://raw.githubusercontent.com/rootSunc/USEquity/main/docs/assets/delisting-returns.svg" alt="Two $10,000 portfolios diverge on January 12. DEAD exits for half its last close, leaving a $1,400 gap at month-end.">
</picture>

Reproduce the returns with Python 3.11+ and [uv](https://docs.astral.sh/uv/).
No account or API keys needed.

```sh
git clone https://github.com/rootSunc/USEquity.git
cd USEquity
uv sync --locked
uv run python examples/delisting_returns.py
```

### Which stock made the difference?

The script creates or reuses `sample-lake/`. Run
`uv run useq --root sample-lake serve --open`, open **returns** and set both dates
to **January 12**. The first row shows a 1% gain at the close and a separate
50% loss on the cash merger.

<picture>
  <source srcset="docs/assets/console-returns.png" type="image/png">
  <img src="https://raw.githubusercontent.com/rootSunc/USEquity/main/docs/assets/console-returns.png" alt="USEquity console for January 12. DEAD has ret of 0.01, delisting_return of −0.5 and delisting_basis of cash_merger.">
</picture>

The sample covers one historical month, so calendar and coverage warnings are
expected. Press Ctrl+C to stop the console. Check both delistings with DuckDB SQL.

```sh
uv run useq --root sample-lake query "
  SELECT trade_date, symbol,
         delisting_return,
         delisting_basis
  FROM returns
  WHERE delisting_return IS NOT NULL
  ORDER BY trade_date"
```

| Stock | Delisting return | Valuation |
| --- | ---: | --- |
| `DEAD` | −50% | The January 12 cash merger pays half the last close. |
| `LATE` | 0% | The January 24 payout is estimated at the last close. |

### When could the market react to earnings?

WIN reports earnings at **16:05 New York time** on January 17, five minutes
after the market closes. The first close that can reflect the news is January 18.

<picture>
  <source srcset="docs/assets/earnings-timing.svg" type="image/svg+xml">
  <img src="https://raw.githubusercontent.com/rootSunc/USEquity/main/docs/assets/earnings-timing.svg" alt="WIN announces earnings after the January 17 close. The first eligible close is January 18.">
</picture>

Run `uv run python` in the same directory to inspect `reaction_date` in a Polars DataFrame.

```python
from usequity import open_lake

lake = open_lake("sample-lake")
events = lake.load(
    "earnings_announcements",
    columns=[
        "event_date",
        "timing",
        "reaction_date",
    ],
)
print(events)
```

Try the [earnings drift and momentum examples](https://github.com/rootSunc/USEquity/blob/main/examples/README.md)
on the same data.

## Connect data sources

Choose sources for a separate database. Set the environment variables below or use a
[credentials file](https://github.com/rootSunc/USEquity/blob/main/docs/en/getting-started/configuration.md)
outside the repository.

| Data | Source and setup |
| --- | --- |
| SEC filings and financials | Set `SEC_USER_AGENT` to your name and contact email. |
| Market-wide prices and corporate actions | Set `APCA_API_KEY_ID` and `APCA_API_SECRET_KEY` for [Alpaca](https://alpaca.markets/), plus `MASSIVE_API_KEY` for [Massive](https://massive.com/). |
| Watchlist prices | Configure the unofficial [Yahoo plugin](https://github.com/rootSunc/USEquity/blob/main/plugins/yahoo/README.md) in `lake.toml`. No key required. Delisted stocks are omitted. |

The commands below use `~/usequity`. Set `USEQUITY_ROOT` before initialization
to choose another location.

> **On Windows, do not move, rename or copy the database directory.**
> Moving or renaming it breaks file references. A copy still points to the original
> files, so cleaning up the copy can delete them.

```sh
uv run useq init      # Run once
uv run useq doctor    # Check setup
uv run useq sources   # List sources
uv run useq sync      # SEC ~3 GB initially
uv run useq status    # Check coverage
```

**Backfill prices.** With Alpaca and Massive configured, check that `status` shows
rows in `security_attributes`. Then fetch daily bars for the month when FB became
META, followed by official closes.

```sh
uv run useq sync --start 2022-06-01 --end 2022-06-30
uv run useq sync --official-closes --start 2022-06-01 --end 2022-06-30
```

For daily bars back to 2016, run `uv run useq sync --start 2016-01-01 --detach`.
To schedule [daily updates](https://github.com/rootSunc/USEquity/blob/main/docs/en/operations/runbook.md)
at 06:30 New York time, run `uv run useq schedule install`.

## Historical queries

**Follow a ticker change.** With June 2022 prices loaded, a query for `META`
returns rows labeled `FB` and then `META`, both under the same `security_id`.

<picture>
  <source srcset="docs/assets/ticker-history.svg" type="image/svg+xml">
  <img src="https://raw.githubusercontent.com/rootSunc/USEquity/main/docs/assets/ticker-history.svg" alt="The same share class trades as FB on June 7 and 8, 2022 and META on June 9 and 10.">
</picture>

```python
from usequity import open_lake

lake = open_lake()
bars = lake.load(
    "daily_bars",
    symbols=["META"],
    start="2022-06-01",
    end="2022-06-30",
    adjust="total_return",
)
prices = bars.select(
    "trade_date", "security_id",
    "symbol", "close", "adj_close",
)
print(prices)
```

**Set a filing cutoff.** With SEC data loaded, use `as_of` to include only filings
EDGAR had accepted by the New York close on May 2, 2024.

```python
from usequity import open_lake

facts = open_lake().load(
    "fundamentals",
    symbols=["AAPL"],
    as_of="2024-05-02T16:00:00-04:00",
)
print(facts.head())
```

**Reproduce a result.** A `snapshot` selects a stored version of the data.
`as_of` limits what was knowable at a given time. For longer studies,
[save the inputs and replay the query](https://github.com/rootSunc/USEquity/blob/main/docs/en/query/guide.md#reproduce-a-result)
before routine cleanup removes the snapshot.

## Data coverage

| Area | Available data |
| --- | --- |
| Prices and returns | Regular-session daily bars from 2016, official closes, splits, dividends, adjustment factors and delisting returns |
| Security history | Listings, ticker changes, delistings and industry codes |
| Financials | SEC filings, XBRL facts, selected US GAAP and IFRS items, share counts and earnings dates |
| Ownership | Insider transactions (Forms 3, 4 and 5) and institutional holdings (13F) |
| Short selling | Off-exchange short volume, short interest and failures to deliver |
| Breadth and valuation | `market_breadth` tracks advances, declines and 52-week total-return highs and lows. `valuation_metrics` provides market caps, P/E, P/B and P/S |
| Rates and macro data | Daily Treasury yield curve and FRED series in `macro_indicators` (VIX, high-yield spread and effective federal funds rate) |

FRED supplies the latest three years of high-yield spreads. Use `end` to filter
observation dates. The CSVs lack release times and revision history, so
`macro_indicators` rejects `as_of`.

Prices cover exchange-listed stocks, ADRs, ETFs and closed-end funds. OTC securities,
options and extended hours are outside the scope.

Before computing returns, check for null `security_id` values. In `returns.flags`,
`delisting_return_estimated` marks a last-close estimate. A
`delisting_return_missing` flag means the payout is unknown. Treat it as missing.

[Methodology and known gaps](https://github.com/rootSunc/USEquity/blob/main/docs/methodology.md) ·
[Tables and columns](https://github.com/rootSunc/USEquity/blob/main/contracts/v1.0.0.json) ·
[Python and SQL guide](https://github.com/rootSunc/USEquity/blob/main/docs/en/query/guide.md)

## Resources

- **Setup and maintenance** · [Quickstart](https://github.com/rootSunc/USEquity/blob/main/docs/en/getting-started/quickstart.md) · [Daily operations](https://github.com/rootSunc/USEquity/blob/main/docs/en/operations/runbook.md)
- **Integrations** · [Read-only MCP server](https://github.com/rootSunc/USEquity/blob/main/docs/en/query/integrations.md#mcp) · [OpenBB](https://github.com/rootSunc/USEquity/blob/main/plugins/openbb/README.md) · [Alpaca quotes](https://github.com/rootSunc/USEquity/blob/main/docs/en/query/integrations.md#quotes)
- **Project** · [Changelog](https://github.com/rootSunc/USEquity/blob/main/CHANGELOG.md) · [Security](https://github.com/rootSunc/USEquity/blob/main/SECURITY.md) · [CNEquity for China A-shares](https://github.com/rootSunc/CNEquity)

The code is licensed under [Apache 2.0](https://github.com/rootSunc/USEquity/blob/main/LICENSE).
Each provider sets its own data terms. Check them before sharing data or using it
commercially. This project does not provide investment advice.
