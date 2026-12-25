# USEquity

**US stock prices, corporate actions and SEC filings in a database on your own machine, built for honest backtests.**

[![CI](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml/badge.svg)](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](https://github.com/rootSunc/USEquity/blob/main/pyproject.toml)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-green)](https://github.com/rootSunc/USEquity/blob/main/LICENSE)

English · [简体中文](https://github.com/rootSunc/USEquity/blob/main/README.zh-CN.md)

Most free price data quietly drops delisted companies, mixes up reused tickers and shows
you filings before the market had them. USEquity keeps track of all three.

| Your backtest needs | What USEquity does |
| --- | --- |
| Companies that disappeared | Keeps delisted securities and records what holders received, or flags it as unknown |
| One company across ticker changes | Links `FB` and `META` through a single `security_id` |
| Only what was known that day | Reads financials as of the moment EDGAR accepted each filing |
| The same answer next year | Saves the data behind a result so you can replay it |

You query it with Python, SQL or the `useq` command. Data stays in local Parquet files,
managed by [DuckLake](https://ducklake.select/).

## Try it in a few minutes

No account or API key needed. Install [uv](https://docs.astral.sh/uv/), then run:

```sh
git clone https://github.com/rootSunc/USEquity.git
cd USEquity
uv sync --locked
uv run python examples/delisting_returns.py
```

This builds a small sample database with four invented stocks and runs the same portfolio twice:

| How the backtest treats a delisted stock | Portfolio return |
| --- | ---: |
| Stops at the last closing price | +11.59% |
| Includes what holders actually received | **−2.41%** |

Browse the sample in your browser with `uv run useq --root sample-lake serve --open`.
It holds only January 2024, so warnings about gaps and an old calendar are expected.

## What you can do with it

These examples need [your own database](#build-your-own-database).

**Follow a company through a ticker change**

```python
from usequity import open_lake

lake = open_lake()
bars = lake.load("daily_bars", symbols=["META"], start="2022-06-01", end="2022-06-30",
                 adjust="total_return")
print(bars.select("trade_date", "security_id", "symbol", "close", "adj_close"))
```

The June 2022 rows show `FB`, then `META`, under one `security_id`.

**See only the financials known at the close**

```python
facts = lake.load("fundamentals", symbols=["AAPL"], start="2023-01-01",
                  as_of="2024-05-02T16:00:00-04:00")
```

**Use SQL from the shell**

```sh
uv run useq query "SELECT trade_date, symbol, close, adj_close
  FROM daily_bars_qfq('2022-06-01', '2022-06-30', symbols := ['META'])"
```

More: [Python and SQL guide](https://github.com/rootSunc/USEquity/blob/main/docs/en/query/guide.md) ·
[momentum and earnings examples](https://github.com/rootSunc/USEquity/blob/main/examples/README.md)

## Build your own database

**1. Choose what you need.**

| I want | Set these environment variables |
| --- | --- |
| Filings and financials | `SEC_USER_AGENT`, your name and email as the SEC asks |
| Prices for the whole market as well | Also `APCA_API_KEY_ID`, `APCA_API_SECRET_KEY` ([Alpaca](https://alpaca.markets/)) and `MASSIVE_API_KEY` ([Massive](https://massive.com/)) |
| Prices for a short watchlist, without keys | None. Use the unofficial [Yahoo plugin](https://github.com/rootSunc/USEquity/blob/main/plugins/yahoo/README.md), which has no delisted stocks |

You can keep keys in a file instead. See [sources and keys](https://github.com/rootSunc/USEquity/blob/main/docs/en/getting-started/configuration.md).

**2. Create the database and download.** It goes to `~/usequity` unless you set `USEQUITY_ROOT`.

```sh
uv run useq init      # once
uv run useq doctor    # checks your setup
uv run useq sync      # the first SEC download is about 3 GB
uv run useq status    # shows what arrived and what is missing
```

**3. Add price history**, once `status` shows rows in `security_attributes`.

```sh
uv run useq sync --start 2016-01-01 --detach
```

**4. Keep it current.** `uv run useq schedule install` updates it every day at 06:30 New York time.

## What's inside

| Topic | Contents |
| --- | --- |
| Prices | Daily bars from 2016, official closes, splits, dividends, adjustment factors, returns with delisting |
| Companies | Listings, past tickers, delistings, industry codes |
| Financials | SEC filings, XBRL facts, standardized fundamentals, share counts, earnings dates |
| Ownership | Insider trades (Forms 3, 4 and 5), institutional holdings (13F) |
| Short selling | Off-exchange short volume, short interest, settlement failures |
| Rates | Daily Treasury yield curve |

Every table and column is listed in the
[data contract](https://github.com/rootSunc/USEquity/blob/main/contracts/v0.2.0.json).

## Before you rely on it

- Prices cover exchange-listed stocks, ADRs, ETFs and closed-end funds. OTC, options and
  extended hours are not included.
- Some delisted stocks have no known final payout. Look for the
  `delisting_return_missing` flag instead of assuming zero.
- Some securities cannot be identified. Check for a null `security_id` before computing returns.
- Fundamentals cover selected US GAAP items.
- **On Windows, do not move, rename or copy a database folder.** A moved one loses
  track of its files. A copy still uses the original's, and cleaning up the copy could
  delete them. Linux and macOS are not affected.

The [methodology](https://github.com/rootSunc/USEquity/blob/main/docs/methodology.md) explains
each table's start date, delay and known gaps.

## Works with

- **AI assistants** through a read-only [MCP server](https://github.com/rootSunc/USEquity/blob/main/docs/en/query/integrations.md#mcp)
- **[OpenBB](https://github.com/rootSunc/USEquity/blob/main/plugins/openbb/README.md)** for daily bars
- **[Live quotes](https://github.com/rootSunc/USEquity/blob/main/docs/en/query/integrations.md#quotes)** from your Alpaca account

## Learn more

[Quickstart](https://github.com/rootSunc/USEquity/blob/main/docs/en/getting-started/quickstart.md) ·
[Daily operations](https://github.com/rootSunc/USEquity/blob/main/docs/en/operations/runbook.md) ·
[Changelog](https://github.com/rootSunc/USEquity/blob/main/CHANGELOG.md) ·
[Contributing](https://github.com/rootSunc/USEquity/blob/main/CONTRIBUTING.md) ·
[Security](https://github.com/rootSunc/USEquity/blob/main/SECURITY.md)

Looking for China A-shares? See the sister project [CNEquity](https://github.com/rootSunc/CNEquity).

## License

The code is under [Apache 2.0](https://github.com/rootSunc/USEquity/blob/main/LICENSE).
The data is not: each provider sets its own terms, so check them before sharing data or
using it commercially. This project does not give investment advice.
