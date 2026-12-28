<div align="center">

# USEquity: US stock market data without survivorship bias

**An open-source, local alternative to CRSP and Compustat for backtesting.**

*Delisted stocks, historical tickers and point-in-time SEC fundamentals. Query them with Python, DuckDB SQL or AI agents.*

[![CI](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/usequity?label=PyPI&style=flat-square&color=0969da)](https://pypi.org/project/usequity/)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-0969da?style=flat-square)](https://github.com/rootSunc/USEquity/blob/main/pyproject.toml)
[![Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-1a7f37?style=flat-square)](https://github.com/rootSunc/USEquity/blob/main/LICENSE)
[![Docs](https://img.shields.io/badge/Docs-GitHub%20Pages-0a7a6a?style=flat-square)](https://rootsunc.github.io/USEquity/)
[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/rootSunc/USEquity/blob/main/examples/quickstart.ipynb)

**[Docs](https://rootsunc.github.io/USEquity/)** · **[Quickstart](https://github.com/rootSunc/USEquity/blob/main/docs/en/getting-started/quickstart.md)** · **[Python & SQL](https://github.com/rootSunc/USEquity/blob/main/docs/en/query/guide.md)** · **[AI / MCP](#ai-agents--mcp)** · **[33 Datasets](#33-datasets-at-a-glance)** · **[Notebook](https://github.com/rootSunc/USEquity/blob/main/examples/quickstart.ipynb)**

**English** | [简体中文](https://github.com/rootSunc/USEquity/blob/main/README.zh-CN.md) | [日本語](https://github.com/rootSunc/USEquity/blob/main/README.ja.md) | [Español](https://github.com/rootSunc/USEquity/blob/main/README.es.md) | [Français](https://github.com/rootSunc/USEquity/blob/main/README.fr.md)

Try it now, with no API key and nothing to clone:

```sh
uvx --from usequity useq demo
```

<img src="https://raw.githubusercontent.com/rootSunc/USEquity/main/docs/assets/useq-demo.gif" width="900" alt="Animated terminal demo running uvx --from usequity useq demo and querying delisting returns with DuckDB SQL.">

</div>

## Survivorship bias in real US stock data

Buy every US common stock trading on the first session of 2016, in equal amounts, and hold for ten years. Of those 4,569 stocks, 2,059 had left the exchanges by the end of 2025. Leave them out, as a list of today's tickers does, and the return looks **34 percentage points** higher, or about 1.3 points a year.

| Holding period | Stocks bought | Later left the exchanges | All stocks | Survivors only | Overstated by |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2016–2020 | 4,569 | 1,332 | +85.0% | +89.7% | **4.7 pp** |
| 2021–2025 | 4,898 | 1,295 | +40.1% | +45.5% | **5.4 pp** |
| 2016–2025 | 4,569 | 2,059 | +185.6% | +219.4% | **33.9 pp** |

Delisting payouts are reinvested across the remaining stocks. Unknown payouts count at the last close. Run [survivorship_bias.py](https://github.com/rootSunc/USEquity/blob/main/examples/survivorship_bias.py) on your own full-market lake to repeat the comparison.

## Why USEquity?

Free price scripts silently inflate backtests: delisted stocks vanish, restated SEC filings leak future numbers, and reused tickers mix unrelated companies. Commercial research databases fix those problems at institutional prices. **USEquity gives you the same research hygiene locally on Parquet + DuckLake.**

| Capability | USEquity | `yfinance` | WRDS (CRSP / Compustat) |
| --- | --- | --- | --- |
| Survivorship-free historical universes (`listed_common`, `liquid`, `market_cap`) | Yes | No | Yes |
| CRSP-style delisting returns (`delisting_return`, `otc_settlements`) | Yes | No | Yes |
| Ticker-change & reuse tracking via stable `security_id` (`FB` → `META`) | Yes | No | Yes |
| Point-in-time SEC financials by exact EDGAR acceptance time (`as_of`) | Yes | No | Yes |
| Local millisecond DuckDB SQL + Polars + reproducible snapshots | Yes | No | Remote only |
| Read-only AI Agent MCP server with anti-hallucination guardrails | Yes | No | No |
| Start of daily price history | 2016 (full market) | Varies (current tickers) | 1925 (CRSP) |
| Cost | Free & Apache 2.0 (free vendor tiers supported) | Free (unofficial) | Enterprise license |

### Core Guarantees

- **Historical universes** — `universe="listed_common"` selects the common stocks listed on each trading day, including those that later delisted.
- **Ticker changes** — Query `META` for June 2022 to follow [FB and META](https://github.com/rootSunc/USEquity/blob/main/docs/assets/ticker-history.svg) under one `security_id`.
- **Point-in-time financials** — Set `as_of` to the closing timestamp with its UTC offset. `fundamentals` excludes SEC filings and amendments accepted after the close.
- **After-hours earnings timing** — `earnings_announcements` maps after-close releases (such as [4:05 p.m. ET](https://github.com/rootSunc/USEquity/blob/main/docs/assets/earnings-timing.svg)) to the next trading session's `reaction_date`.
- **Reproducible studies** — Pin a DuckLake `snapshot`, or freeze receipts and data with `useq snapshot create` / `replay` for exact verification later.

## 60-Second Quick Start (Zero API Keys)

**1. Run the instant delisting-bias demo**

Run `uvx --from usequity useq demo` with Python 3.11+ and [uv](https://docs.astral.sh/uv/).

<details>
<summary>Or install with pip / run in browser</summary>

```sh
pip install usequity
useq demo --open   # prints the showcase and opens the local Web Console
```

You can also run the interactive walkthrough directly in [Google Colab](https://colab.research.google.com/github/rootSunc/USEquity/blob/main/examples/quickstart.ipynb) or locally via [examples/quickstart.ipynb](https://github.com/rootSunc/USEquity/blob/main/examples/quickstart.ipynb).

</details>

The demo builds `sample-lake/` from invented prices and runs a daily equal-weight portfolio over January 2024. Valuing each stock at its last close gives **+11.59%**; accounting for delisting payouts turns the exact same portfolio into **−2.41%** (**−14.00 pp** of delisting bias removed).

<p align="center">
<picture>
  <source srcset="docs/assets/delisting-returns.svg" type="image/svg+xml">
  <img src="https://raw.githubusercontent.com/rootSunc/USEquity/main/docs/assets/delisting-returns.svg" width="900" alt="The simulated portfolio starts January 2024 at $10,000. It ends at $11,159 using last closes or $9,759 with the January 12 cash merger payout.">
</picture>
</p>

**2. Query the lake in Python or DuckDB SQL**

```python
from usequity import open_lake

lake = open_lake("sample-lake")
rows = lake.load("returns", symbols=["DEAD"], start="2024-01-12")
print(rows.select("trade_date", "symbol", "ret", "delisting_return", "delisting_basis"))
```

Need split-adjusted prices right away without building a lake? Call `usequity.bars("AAPL", start="2024-01-01", adjust="split", lake=False)` (uses Yahoo's unofficial chart endpoint; current tickers only). On a lake, `adjust` supports `"split"` (alias `"qfq"`, latest-bar scale), `"backward"` (alias `"hfq"`, first-bar scale), and `"total_return"`.

<details>
<summary>Compare both delistings in DuckDB SQL</summary>

```sh
useq --root sample-lake query "
  SELECT symbol, trade_date, ret, delisting_return, delisting_basis
  FROM returns
  WHERE delisting_return IS NOT NULL
  ORDER BY trade_date"
```

`DEAD` closed up +1% on January 12, then settled at half the closing price in a cash merger (`−50%`, `cash_merger`). `LATE` estimates proceeds at last close (`0%`, `last_close`).

</details>

**3. Explore in your browser**

Run `useq --root sample-lake serve --open` (or `useq demo --open`) to inspect tables, coverage heatmaps, checks, and sync history in the [local Web Console](https://github.com/rootSunc/USEquity/blob/main/docs/assets/console-returns.png). Try the [momentum, earnings drift, and notebook examples](https://github.com/rootSunc/USEquity/blob/main/examples/README.md) on the same lake.

## AI Agents & MCP

USEquity ships a built-in, read-only **Model Context Protocol (MCP)** server (`useq mcp`) designed specifically to prevent LLM financial hallucinations:

- **Explicit data contract on startup** — `describe_lake` injects rules warning the agent that stored bars are unadjusted (`adjust="split"` / `"backward"` / `"total_return"`), tickers change owners, and `returns.ret` is CRSP-style total return.
- **Mandatory point-in-time `as_of`** — `query_fundamentals` refuses calls without a knowledge cutoff, preventing accidental look-ahead bias.
- **Honest truncation** — Every tabular tool returns the true `total` row count and `truncated` flag so an agent never averages a 200-row page and calls it the market.
- **Sandboxed DuckDB SQL** — `run_sql` enforces a single `SELECT` statement with DuckDB external access disabled and locked to `data/`.

<p align="center">
<picture>
  <source srcset="docs/assets/mcp-guardrails.svg" type="image/svg+xml">
  <img src="https://raw.githubusercontent.com/rootSunc/USEquity/main/docs/assets/mcp-guardrails.svg" width="900" alt="AI Agent querying USEquity over read-only MCP tools guarded by price-adjustment rules, mandatory as_of cutoffs, and sandboxed SELECT-only DuckDB SQL.">
</picture>
</p>

Add USEquity to **Claude Desktop**, **Cursor**, **Claude Code**, or any MCP client:

```json
{
  "mcpServers": {
    "usequity": {
      "command": "uvx",
      "args": ["--from", "usequity", "useq", "--root", "sample-lake", "mcp"]
    }
  }
}
```

*(Omit `"--root", "sample-lake"` once you initialize your full lake at `~/usequity`. See [MCP & live quotes guide](https://github.com/rootSunc/USEquity/blob/main/docs/en/query/integrations.md).)*

## 33 Datasets at a Glance

<p align="center">
<picture>
  <source srcset="docs/assets/data-flow.svg" type="image/svg+xml">
  <img src="https://raw.githubusercontent.com/rootSunc/USEquity/main/docs/assets/data-flow.svg" width="900" alt="USEquity syncs market data, SEC filings and economic series to local Parquet files managed by DuckLake. Query them with Python, DuckDB SQL, the useq CLI or MCP.">
</picture>
</p>

Every table is stored as local Parquet managed by DuckLake and queryable via Polars, DuckDB SQL, CLI, or MCP. See the [full methodology](https://github.com/rootSunc/USEquity/blob/main/docs/methodology.md) and [schema contract](https://github.com/rootSunc/USEquity/blob/main/contracts/v1.1.0.json).

| Category | Datasets | Key Research Capabilities |
| --- | --- | --- |
| **Prices & Returns** | `daily_bars`, `official_closes`, `returns`, `otc_settlements`, `corporate_actions`, `adj_factors`, `market_breadth`, `valuation_metrics` | Official consolidated closes, splits/dividends/spin-offs, CRSP-style total & delisting returns, 52-week breadth, trailing valuation ratios |
| **SEC Filings & Fundamentals** | `fundamentals`, `financial_facts`, `filings`, `filing_events`, `earnings_announcements`, `cover_pages`, `shares_outstanding`, `issuers`, `industry_classification` | Point-in-time US GAAP & IFRS financials with exact EDGAR `accepted_at` cutoffs and after-hours `reaction_date` |
| **Insiders & Institutions** | `insider_transactions`, `insider_owners`, `insider_footnotes`, `institutional_holdings`, `institutional_reports`, `security_cusips` | Form 4 insider buys/sells with ownership footnotes and Form 13F institutional holdings |
| **Short Selling & Microstructure** | `short_volume`, `short_interest`, `fails_to_deliver` | FINRA daily off-exchange short volume, bi-monthly short interest, SEC CNS fails-to-deliver (FTD) |
| **Identity & Calendar** | `trading_calendar`, `securities`, `security_attributes`, `security_aliases`, `security_events` | Historical ticker intervals, exchange/asset-type history, listings, renames, and delistings |
| **Macro & Rates** | `treasury_rates`, `macro_indicators` | U.S. Treasury yield curve, VIX, high-yield OAS spread, effective federal funds rate |

## Data Sources & Tiered Setup

Start with **zero vendor API keys**, or connect free-tier market data keys for full survivorship-free U.S. coverage.

| Source | Coverage | Access |
| --- | --- | --- |
| **SEC EDGAR** | Financial statements, Form 4 insider trades, 13F holdings, FTDs | Name & email (`SEC_USER_AGENT`), **no API key** |
| **FINRA** | Off-exchange short volume and short interest | **No key** |
| **U.S. Treasury & FRED** | Yield curve, VIX, high-yield spread, effective fed funds rate | **No key** |
| **Yahoo plugin** ([`usequity-yahoo`](https://github.com/rootSunc/USEquity/blob/main/plugins/yahoo/README.md)) | Watchlist daily bars, splits & dividends (active tickers only) | **No key** (unofficial) |
| **Alpaca** & **Massive** *(formerly Polygon.io)* | Full-market daily bars from 2016, official closes, splits & dividends, delisted history | **Free tiers available** (API keys for both) |

### Build Your Own Lake

```sh
pip install usequity          # or: uv tool install usequity
useq init                     # creates ~/usequity once
useq doctor                   # verify install & DuckDB extensions
useq sources                  # inspect active sources and missing keys
useq sync                     # incremental sync & gap retries
useq status                   # coverage summary
```

- **Without API keys:** add `usequity-yahoo` to sync a watchlist. SEC EDGAR, FINRA, FRED and Treasury data need no key either.
- **Full market, delisted stocks included:** [add free Alpaca and Massive keys](https://github.com/rootSunc/USEquity/blob/main/docs/en/getting-started/configuration.md), then [backfill prices](https://github.com/rootSunc/USEquity/blob/main/docs/en/getting-started/quickstart.md#add-price-history).
- **Skip the first 3 GB SEC download:** check a prebuilt copy with `useq sec verify <path-or-url>`, then load it with `useq sec import <path-or-url>` before the first `sync`.

> **On Windows, keep the lake in its original directory.** Moving or renaming breaks file references. A copy still points to the original files, so cleaning it up can delete them.

## Ecosystem & Integrations

- **OpenBB Platform** — Read local USEquity bars directly inside OpenBB via [`openbb-usequity`](https://github.com/rootSunc/USEquity/blob/main/plugins/openbb/README.md).
- **Live Quotes & Intraday** — `useq quote AAPL MSFT`, `useq quote --board nasdaq --sort pct_change --top 20`, or `usequity.bars("AAPL", adjust="split", include_now=True)` for provisional live session bars.
- **Sister Market** — [CNEquity](https://github.com/rootSunc/CNEquity) shares the same DuckLake core and MCP tool contracts for China A-shares.

## Documentation & Community

[Documentation Site](https://rootsunc.github.io/USEquity/) · [Daily Runbook](https://github.com/rootSunc/USEquity/blob/main/docs/en/operations/runbook.md) · [Development](https://github.com/rootSunc/USEquity/blob/main/docs/en/development.md) · [Contributing](https://github.com/rootSunc/USEquity/blob/main/CONTRIBUTING.md) · [Changelog](https://github.com/rootSunc/USEquity/blob/main/CHANGELOG.md) · [Security](https://github.com/rootSunc/USEquity/blob/main/SECURITY.md)

Code is licensed under [Apache 2.0](https://github.com/rootSunc/USEquity/blob/main/LICENSE). Each provider’s terms apply to its data. This project does not provide investment advice.
