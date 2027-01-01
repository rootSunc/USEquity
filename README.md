<div align="center">

<img src="https://raw.githubusercontent.com/rootSunc/USEquity/main/docs/assets/logo.svg" width="60" height="60" alt="USEquity logo">

# USEquity

### The open-source, local alternative to CRSP & Compustat.

**Survivorship-bias-free US stock market data — delisted stocks, ticker renames, CRSP delisting returns, and point-in-time SEC financials in local Parquet + DuckLake.**

<sub>`442M+ Rows` · `33 Datasets` · `21,500+ Delisted Stocks` · `Exact EDGAR as_of` · `Python · DuckDB SQL · Web Studio · MCP`</sub>

<br>

[![PyPI](https://img.shields.io/pypi/v/usequity?label=PyPI&style=for-the-badge&color=00775f&labelColor=0d151e)](https://pypi.org/project/usequity/)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-00775f?style=for-the-badge&labelColor=0d151e)](https://github.com/rootSunc/USEquity/blob/main/pyproject.toml)
[![Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-00775f?style=for-the-badge&labelColor=0d151e)](https://github.com/rootSunc/USEquity/blob/main/LICENSE)
[![CI](https://img.shields.io/github/actions/workflow/status/rootSunc/USEquity/ci.yml?branch=main&style=for-the-badge&label=CI&labelColor=0d151e)](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml)
[![Open in Colab](https://img.shields.io/badge/Colab-Try_Live-f59e0b?style=for-the-badge&logo=googlecolab&logoColor=white&labelColor=0d151e)](https://colab.research.google.com/github/rootSunc/USEquity/blob/main/examples/quickstart.ipynb)

**[Docs](https://rootsunc.github.io/USEquity/)** · **[60s Quickstart](#try-it-in-60-seconds)** · **[Product Tour](#inside-the-local-research-studio)** · **[AI Agents / MCP](#ai-agents--mcp)** · **[33 Datasets](#33-datasets-at-a-glance)**

**English** | [简体中文](https://github.com/rootSunc/USEquity/blob/main/README.zh-CN.md) | [繁體中文](https://github.com/rootSunc/USEquity/blob/main/README.zh-TW.md) | [日本語](https://github.com/rootSunc/USEquity/blob/main/README.ja.md) | [한국어](https://github.com/rootSunc/USEquity/blob/main/README.ko.md) | [Español](https://github.com/rootSunc/USEquity/blob/main/README.es.md) | [Français](https://github.com/rootSunc/USEquity/blob/main/README.fr.md) | [Deutsch](https://github.com/rootSunc/USEquity/blob/main/README.de.md) | [Português (Brasil)](https://github.com/rootSunc/USEquity/blob/main/README.pt-BR.md)

<br>

<img src="https://raw.githubusercontent.com/rootSunc/USEquity/main/docs/assets/useq-demo.gif" width="960" alt="USEquity Research Studio interactive tour: SIVB -100% worthless delisting return, FB to META ticker lineage with reused-ticker ETFs isolated, point-in-time SEC 10-K/10-Q filings alongside millisecond DuckDB SQL, and 442M-row 10-year coverage heatmap.">

<br>

**Try it right now — zero API keys, nothing to clone:**

```sh
uvx --from usequity useq demo --open
```

</div>

---

## Why Free Backtests Lie: The +34.8 pp Survivorship Mirage

Buy every US common stock trading on the first session of 2016 in equal amounts and hold for ten years. Out of **4,649 stocks**, **2,133 (45.9%) had left the exchanges** by the end of 2025 — bankruptcies (`SIVB`, `BBBY`), cash buyouts (`TWTR`, `ATVI`, `SPLK`), and stock mergers (`CELG`, `RTN`). Drop them — as any list of today's tickers silently does — and your 10-year return looks **+34.8 percentage points higher than reality**.

<p align="center">
<picture>
  <source srcset="docs/assets/survivorship-bias-real.svg" type="image/svg+xml">
  <img src="https://raw.githubusercontent.com/rootSunc/USEquity/main/docs/assets/survivorship-bias-real.svg" width="960" alt="Real 2016–2025 US stock market survivorship bias: equal-weight $10,000 portfolio across all 4,649 common stocks reaches $28,581 (+185.8%) including 2,133 delisted stocks, versus $32,065 (+220.7%) for survivors only — an overstatement of +34.8 percentage points.">
</picture>
</p>

| Holding Period | Stocks Bought | Delisted Before End | All Stocks (Real) | Survivors Only (Biased) | Overstated By |
| --- | ---: | ---: | ---: | ---: | ---: |
| **2016–2020** | 4,649 | 1,387 (29.8%) | +85.7% | +89.8% | **+4.2 pp** |
| **2021–2025** | 4,947 | 1,330 (26.9%) | +40.2% | +45.6% | **+5.4 pp** |
| **2016–2025** | 4,649 | 2,133 (45.9%) | **+185.8%** | **+220.7%** | **+34.8 pp** |

<sub>Delisting payouts are reinvested across remaining stocks; unknown payouts value at the last close. Reproduce on your own lake with [`examples/survivorship_bias.py`](https://github.com/rootSunc/USEquity/blob/main/examples/survivorship_bias.py).</sub>

---

## Inside the Local Research Studio

Run `useq serve --open` (or `useq demo --open`) to explore active & delisted securities, ticker renames, point-in-time SEC filings, millisecond DuckDB SQL, and 10-year coverage heatmaps — **100% local, strictly read-only, dark & light mode, English & 中文**.

<table>
  <tr>
    <td width="50%" valign="top">
      <a href="https://raw.githubusercontent.com/rootSunc/USEquity/main/docs/assets/console-delisting.png">
        <img src="https://raw.githubusercontent.com/rootSunc/USEquity/main/docs/assets/console-delisting.png" alt="Research Studio showing delisted stock SIVB with -100% worthless CRSP delisting return">
      </a>
      <br>
      <b>Delisted Stocks Preserved (<code>SIVB −100%</code>)</b><br>
      <sub>Full history up to collapse plus CRSP-style <code>delisting_return</code> &amp; <code>delisting_basis</code> (<code>worthless</code>, <code>cash_merger</code>, <code>stock_merger</code>).</sub>
    </td>
    <td width="50%" valign="top">
      <a href="https://raw.githubusercontent.com/rootSunc/USEquity/main/docs/assets/console-explore.png">
        <img src="https://raw.githubusercontent.com/rootSunc/USEquity/main/docs/assets/console-explore.png" alt="Research Studio showing META seamless FB to META ticker lineage and reused-ticker ETF collision isolation">
      </a>
      <br>
      <b>Ticker Lineage &amp; Reuse Isolation (<code>FB → META</code>)</b><br>
      <sub>Follows one company seamlessly across renames under a stable <code>security_id</code> while isolating unrelated ETFs that reused <code>FB</code> or <code>META</code>.</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <a href="https://raw.githubusercontent.com/rootSunc/USEquity/main/docs/assets/console-returns.png">
        <img src="https://raw.githubusercontent.com/rootSunc/USEquity/main/docs/assets/console-returns.png" alt="Point-in-time SEC 10-K/10-Q financials alongside live sandboxed DuckDB SQL Studio">
      </a>
      <br>
      <b>Point-in-Time SEC + Sandboxed DuckDB SQL</b><br>
      <sub>Time-travel 10-K/10-Q filings by exact EDGAR <code>as_of</code> cutoff and run millisecond <code>SELECT</code>-only SQL directly over Parquet.</sub>
    </td>
    <td width="50%" valign="top">
      <a href="https://raw.githubusercontent.com/rootSunc/USEquity/main/docs/assets/console-overview.png">
        <img src="https://raw.githubusercontent.com/rootSunc/USEquity/main/docs/assets/console-overview.png" alt="USEquity Overview showing 33 datasets, 442M rows, and 10-year monthly coverage heatmap">
      </a>
      <br>
      <b>442M Rows · 10-Year Coverage Heatmap</b><br>
      <sub>Inspect row density, missing sessions, known vendor losses, and DuckLake snapshot revisions across all 33 datasets at a glance.</sub>
    </td>
  </tr>
</table>

<details>
<summary><b>Preview the Daily Operations &amp; Quality Checks Dashboard</b> (<code>/ops</code>)</summary>
<br>
<p align="center">
  <img src="https://raw.githubusercontent.com/rootSunc/USEquity/main/docs/assets/console-ops.png" width="900" alt="USEquity Operations Dashboard showing data readiness, daily sync schedule, closing price evidence, and quality checks.">
</p>
</details>

---

## USEquity vs. `yfinance` vs. WRDS (CRSP / Compustat)

| Capability | **USEquity** | `yfinance` | WRDS (CRSP / Compustat) |
| --- | :---: | :---: | :---: |
| Survivorship-free historical universes (`listed_common`, `liquid_common`, `market_cap`) | ✅ | ❌ | ✅ |
| CRSP-style delisting returns (`delisting_return`, `otc_settlements`) | ✅ | ❌ | ✅ |
| Ticker rename & reuse isolation via stable `security_id` (`FB` → `META`) | ✅ | ❌ | ✅ |
| Point-in-time SEC financials by exact EDGAR `accepted_at` (`as_of`) | ✅ | ❌ | ✅ |
| Local millisecond DuckDB SQL + Polars + interactive Web Research Studio | ✅ | ❌ | ❌ *(remote only)* |
| Read-only AI Agent MCP server with anti-hallucination guardrails | ✅ | ❌ | ❌ |
| Reproducible frozen study snapshots & receipts (`useq snapshot`) | ✅ | ❌ | ❌ |
| Daily price history start | **2016** *(full US market)* | Varies *(active only)* | 1925 *(CRSP)* |
| Cost | **Free & Apache 2.0** | Free *(unofficial)* | Enterprise license |

### Built for Research Hygiene

- **Historical universes** — `universe="listed_common"` or `universe="liquid_common"` selects the exact stocks trading on each session, including those that later delisted.
- **Reuse-safe ticker history** — Querying `META` across June 2022 seamlessly joins [FB and META](https://github.com/rootSunc/USEquity/blob/main/docs/assets/ticker-history.svg) under one `security_id` without leaking unrelated ETFs that reused the symbols.
- **Zero SEC look-ahead** — Pass `as_of` with a UTC offset to `fundamentals`; filings and amendments accepted after the close are strictly excluded.
- **After-hours earnings timing** — `earnings_announcements` maps post-close releases (e.g. [4:05 p.m. ET](https://github.com/rootSunc/USEquity/blob/main/docs/assets/earnings-timing.svg)) to the next trading session's `reaction_date`.

---

## Try It in 60 Seconds

### 1. Zero-API-Key Instant Demo

```sh
uvx --from usequity useq demo --open
```

Creates a self-contained `sample-lake/`, quantifies delisting bias (**+11.59%** last-close vs **−2.41%** with CRSP payouts = **−14.00 pp** bias removed), and opens the local Research Studio.

<p align="center">
  <img src="https://raw.githubusercontent.com/rootSunc/USEquity/main/docs/assets/cli-quickstart.gif" width="880" alt="Terminal demo running uvx --from usequity useq demo --open and querying delisting returns with DuckDB SQL.">
</p>

<details>
<summary>Alternative: install with pip, run in Google Colab, or view the sample-lake payout chart</summary>

```sh
pip install usequity
useq demo --open
```

Run interactively in [Google Colab](https://colab.research.google.com/github/rootSunc/USEquity/blob/main/examples/quickstart.ipynb) or locally via [`examples/quickstart.ipynb`](https://github.com/rootSunc/USEquity/blob/main/examples/quickstart.ipynb) and the [momentum / earnings-drift examples](https://github.com/rootSunc/USEquity/blob/main/examples/README.md).

<p align="center">
<picture>
  <source srcset="docs/assets/delisting-returns.svg" type="image/svg+xml">
  <img src="https://raw.githubusercontent.com/rootSunc/USEquity/main/docs/assets/delisting-returns.svg" width="860" alt="Simulated $10,000 portfolio ending at $11,159 using last closes vs $9,759 with the cash merger delisting payout.">
</picture>
</p>

</details>

### 2. Query in Python (Polars) or DuckDB SQL

```python
from usequity import open_lake

lake = open_lake("sample-lake")

# CRSP-style total returns including terminal delisting payouts
rows = lake.load("returns", symbols=["DEAD"], start="2024-01-12")
print(rows.select("trade_date", "symbol", "ret", "delisting_return", "delisting_basis"))
```

```sh
useq --root sample-lake query "
  SELECT symbol, trade_date, ret, delisting_return, delisting_basis
  FROM returns
  WHERE delisting_return IS NOT NULL
  ORDER BY trade_date"
```

> **Need quick split-adjusted prices without building a lake?** Call `usequity.bars("AAPL", start="2024-01-01", adjust="split", lake=False)` (Yahoo unofficial chart endpoint; current tickers only). On a lake, `adjust` supports `"split"` (`"qfq"`), `"backward"` (`"hfq"`), `"split_only"`, and `"total_return"`.

---

## AI Agents & MCP

USEquity ships a read-only **Model Context Protocol (MCP)** server (`useq mcp`) engineered specifically to prevent LLM financial hallucinations:

<p align="center">
<picture>
  <source srcset="docs/assets/mcp-guardrails.svg" type="image/svg+xml">
  <img src="https://raw.githubusercontent.com/rootSunc/USEquity/main/docs/assets/mcp-guardrails.svg" width="960" alt="USEquity read-only MCP guardrails: price adjustment contract, mandatory as_of cutoff, honest total and truncated pagination, and sandboxed SELECT-only DuckDB SQL locked to data/.">
</picture>
</p>

Drop into **Claude Desktop**, **Cursor**, **Claude Code**, or any MCP client:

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

<sub>Omit <code>"--root", "sample-lake"</code> once you initialize your full lake at <code>~/usequity</code>. See the <a href="https://github.com/rootSunc/USEquity/blob/main/docs/en/query/integrations.md">MCP &amp; live quotes guide</a>.</sub>

---

## 33 Datasets at a Glance

<p align="center">
<picture>
  <source srcset="docs/assets/data-flow.svg" type="image/svg+xml">
  <img src="https://raw.githubusercontent.com/rootSunc/USEquity/main/docs/assets/data-flow.svg" width="960" alt="USEquity architecture: Alpaca, Massive, SEC EDGAR, FINRA, Treasury, FRED, and Yahoo sync into local Parquet managed by DuckLake, serving Python/Polars, DuckDB SQL, Web Research Studio, and AI Agents over MCP.">
</picture>
</p>

| Category | Datasets | Research Capabilities |
| --- | --- | --- |
| **Prices & Returns** | `daily_bars`, `official_closes`, `returns`, `otc_settlements`, `corporate_actions`, `adj_factors`, `market_breadth`, `valuation_metrics` | Consolidated closes, splits/dividends/spin-offs, CRSP-style total & delisting returns, 52-week breadth, trailing valuation ratios |
| **SEC Filings & Fundamentals** | `fundamentals`, `financial_facts`, `filings`, `filing_events`, `earnings_announcements`, `cover_pages`, `shares_outstanding`, `issuers`, `industry_classification` | Point-in-time US GAAP & IFRS financials by exact EDGAR `accepted_at` and after-hours `reaction_date` |
| **Insiders & Institutions** | `insider_transactions`, `insider_owners`, `insider_footnotes`, `institutional_holdings`, `institutional_reports`, `security_cusips` | Form 4 insider buys/sells with footnotes & Form 13F institutional holdings |
| **Short Selling & Microstructure** | `short_volume`, `short_interest`, `fails_to_deliver` | FINRA daily off-exchange short volume, bi-monthly short interest, SEC CNS fails-to-deliver (FTD) |
| **Identity & Calendar** | `trading_calendar`, `securities`, `security_attributes`, `security_aliases`, `security_events` | Historical ticker intervals, exchange/asset-type changes, listings, renames, delistings |
| **Macro & Rates** | `treasury_rates`, `macro_indicators` | U.S. Treasury yield curve, VIX, high-yield OAS spread, effective federal funds rate |

<sub>Full definitions in [`docs/methodology.md`](https://github.com/rootSunc/USEquity/blob/main/docs/methodology.md) and [`contracts/v1.3.0.json`](https://github.com/rootSunc/USEquity/blob/main/contracts/v1.3.0.json).</sub>

---

## Build Your Own Full-Market Lake

Start with **zero vendor API keys** (SEC EDGAR, FINRA, Treasury, FRED + optional [`usequity-yahoo`](https://github.com/rootSunc/USEquity/blob/main/plugins/yahoo/README.md) watchlist), or add **free-tier Alpaca + Massive** keys for full survivorship-free US market coverage since 2016:

| Source | Data Provided | Cost / Access |
| --- | --- | --- |
| **SEC EDGAR** | Financials, Form 4 insiders, 13F holdings, FTDs | Name & email (`SEC_USER_AGENT`) · **No key** |
| **FINRA** | Off-exchange short volume & short interest | **No key** |
| **U.S. Treasury & FRED** | Yield curve, VIX, high-yield OAS, fed funds | **No key** |
| **Yahoo plugin** ([`usequity-yahoo`](https://github.com/rootSunc/USEquity/blob/main/plugins/yahoo/README.md)) | Active watchlist bars, splits & dividends | **No key** *(unofficial)* |
| **Alpaca** & **Massive** *(ex-Polygon.io)* | Full-market 2016+ bars, official closes, splits/dividends, delisted history | **Free tiers available** *(API keys)* |

```sh
pip install usequity          # or: uv tool install usequity
useq init                     # creates ~/usequity once
useq doctor && useq sources   # verify DuckDB extensions & active sources
useq sync                     # incremental sync & gap retries
useq serve --open             # open local Research Studio & Operations
```

- **Full-market backfill:** [configure free Alpaca & Massive keys](https://github.com/rootSunc/USEquity/blob/main/docs/en/getting-started/configuration.md), then [backfill from 2016](https://github.com/rootSunc/USEquity/blob/main/docs/en/getting-started/quickstart.md#add-price-history).
- **Skip the initial 3 GB SEC download:** verify and import a prebuilt copy with `useq sec verify <path-or-url>` and `useq sec import <path-or-url>`.

> **Windows note:** Keep the lake in its original folder — moving, renaming, or copying breaks DuckLake file references and cleaning a copy can delete original files.

---

## Ecosystem & Community

- **OpenBB Platform** — Query local USEquity data directly in OpenBB via [`openbb-usequity`](https://github.com/rootSunc/USEquity/blob/main/plugins/openbb/README.md).
- **Live Quotes & Intraday** — `useq quote AAPL MSFT`, `useq quote --board nasdaq --top 20`, or `usequity.bars("AAPL", adjust="split", include_now=True)`.
- **China A-Shares Sister Project** — [CNEquity](https://github.com/rootSunc/CNEquity) shares the same DuckLake engine and MCP contract.

[Documentation](https://rootsunc.github.io/USEquity/) · [Daily Runbook](https://github.com/rootSunc/USEquity/blob/main/docs/en/operations/runbook.md) · [Development](https://github.com/rootSunc/USEquity/blob/main/docs/en/development.md) · [Contributing](https://github.com/rootSunc/USEquity/blob/main/CONTRIBUTING.md) · [Changelog](https://github.com/rootSunc/USEquity/blob/main/CHANGELOG.md) · [Security](https://github.com/rootSunc/USEquity/blob/main/SECURITY.md)

<sub>Code licensed under <a href="https://github.com/rootSunc/USEquity/blob/main/LICENSE">Apache 2.0</a>. Market data remains subject to each provider's terms. This project does not provide investment advice.</sub>
