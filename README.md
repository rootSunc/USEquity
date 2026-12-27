# USEquity

[![CI](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml/badge.svg)](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](https://github.com/rootSunc/USEquity/blob/main/pyproject.toml)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-green)](https://github.com/rootSunc/USEquity/blob/main/LICENSE)

**English** · [简体中文](https://github.com/rootSunc/USEquity/blob/main/README.zh-CN.md) · [日本語](https://github.com/rootSunc/USEquity/blob/main/README.ja.md) · [Español](https://github.com/rootSunc/USEquity/blob/main/README.es.md) · [Français](https://github.com/rootSunc/USEquity/blob/main/README.fr.md)

**A local database for U.S. equity backtests.** Follow stocks across ticker changes,
include delisting returns and query SEC filings as of each market close.

<picture>
  <source srcset="docs/assets/data-flow.svg" type="image/svg+xml">
  <img src="https://raw.githubusercontent.com/rootSunc/USEquity/main/docs/assets/data-flow.svg" alt="USEquity syncs market data, SEC filings and economic series into local Parquet files managed by DuckLake. Query them with Python, DuckDB SQL or the useq CLI.">
</picture>

[Quickstart](https://github.com/rootSunc/USEquity/blob/main/docs/en/getting-started/quickstart.md) · [Python and SQL](https://github.com/rootSunc/USEquity/blob/main/docs/en/query/guide.md) · [Datasets and methodology](https://github.com/rootSunc/USEquity/blob/main/docs/methodology.md) · [Examples](https://github.com/rootSunc/USEquity/blob/main/examples/README.md) · [Operations](https://github.com/rootSunc/USEquity/blob/main/docs/en/operations/runbook.md)

## Run the sample

Use Python 3.11+ and [uv](https://docs.astral.sh/uv/). The script creates `sample-lake/`
with data for four fictional stocks. No API keys required.

```sh
git clone https://github.com/rootSunc/USEquity.git
cd USEquity
uv sync --locked
uv run python examples/delisting_returns.py
```

The portfolio rebalances to equal weights daily. In January 2024, it returned
**+11.59%** using each stock’s last close and **−2.41%** after delisting payouts.
[Compare the returns](https://github.com/rootSunc/USEquity/blob/main/docs/assets/delisting-returns.svg).

On January 12, `DEAD` closed up 1%, but a cash merger paid just half that price.
Run `uv run python` to inspect both returns in a Polars DataFrame.

```python
from usequity import open_lake

lake = open_lake("sample-lake")
rows = lake.load(
    "returns", symbols=["DEAD"],
    start="2024-01-12",
)
print(rows.select("ret", "delisting_return", "delisting_basis"))
```

Back in the shell, run `uv run useq --root sample-lake serve --open` to explore the
[returns table](https://github.com/rootSunc/USEquity/blob/main/docs/assets/console-returns.png) in a browser.

## Point-in-time queries

| Parameter or field | Example |
| :--- | :--- |
| `universe` | Select `listed_common` for the common stocks listed on each trading day, including those that later delisted. |
| `security_id` | Query `daily_bars` with `symbols=["META"]` to get [both FB and META](https://github.com/rootSunc/USEquity/blob/main/docs/assets/ticker-history.svg) under one ID. |
| `as_of` | Pass the closing timestamp with its UTC offset to `fundamentals`. The query excludes filings EDGAR accepted after the close. |
| `reaction_date` | In the sample, `WIN` reported [after the January 17 close](https://github.com/rootSunc/USEquity/blob/main/docs/assets/earnings-timing.svg). The first closing price that could reflect the news was on January 18. |

[DuckLake](https://ducklake.select/) tracks local Parquet files by `snapshot`.
To repeat a study after a snapshot expires, [save the inputs for replay](https://github.com/rootSunc/USEquity/blob/main/docs/en/query/guide.md#reproduce-a-result).

## Sync market data

[Configure your sources](https://github.com/rootSunc/USEquity/blob/main/docs/en/getting-started/configuration.md)
before creating a separate database. The default location is `~/usequity`.

- **SEC filings** require your name and contact email in `SEC_USER_AGENT`. The first full download is about 3 GB.
- **Market-wide daily bars** go back to 2016 and require Alpaca and Massive credentials.

> **Windows** — Do not move, rename or copy the database directory.
> A copy still points to the original files and cleaning it up can delete them.

```sh
uv run useq init
uv run useq doctor
uv run useq sources
uv run useq sync
uv run useq status
```

[Backfill prices](https://github.com/rootSunc/USEquity/blob/main/docs/en/getting-started/quickstart.md#add-price-history) · [Schedule updates](https://github.com/rootSunc/USEquity/blob/main/docs/en/operations/runbook.md#schedule-a-daily-sync) · [MCP and OpenBB](https://github.com/rootSunc/USEquity/blob/main/docs/en/query/integrations.md) · [Yahoo watchlists](https://github.com/rootSunc/USEquity/blob/main/plugins/yahoo/README.md)

## Project

[Contributing](https://github.com/rootSunc/USEquity/blob/main/CONTRIBUTING.md) · [Project layout and checks](https://github.com/rootSunc/USEquity/blob/main/docs/en/development.md) · [Changelog](https://github.com/rootSunc/USEquity/blob/main/CHANGELOG.md) · [Security](https://github.com/rootSunc/USEquity/blob/main/SECURITY.md) · [CNEquity for China A-shares](https://github.com/rootSunc/CNEquity)

Code is licensed under [Apache 2.0](https://github.com/rootSunc/USEquity/blob/main/LICENSE).
Each provider’s terms apply to its data. This project does not provide investment advice.
