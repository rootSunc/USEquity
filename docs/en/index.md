# USEquity

Open-source, local CRSP & Compustat alternative on DuckDB and DuckLake. Keep daily US prices,
historical tickers, CRSP-style delisting returns, and point-in-time SEC filings in local
Parquet files — ready for Python, DuckDB SQL, and AI agents (MCP).

[Try the 60-second demo](getting-started/quickstart.md){ .md-button .md-button--primary }
[Browse 33 datasets](datasets/catalog.md){ .md-button }

## Choose a starting point

- **Try with zero API keys.** Run `uvx --from usequity useq demo` (or `pip install usequity && useq demo --open`) to see survivorship & delisting bias in action.
- **Build a lake.** Check [sources and credentials](getting-started/configuration.md) (zero-key tier or free-tier Alpaca + Massive, formerly Polygon.io), then start with a small query.
- **Query historical data.** Look up [field types and keys](datasets/schema.md), check [what was knowable](methodology.md) and [query the lake](query/guide.md).
- **Connect an AI agent.** Expose your local lake over read-only MCP with [Quotes and integrations](query/integrations.md).
- **Check the last update.** Open [Operations](operations/runbook.md) to identify missing sessions, pending retries and outdated checks. Follow the [troubleshooting guide](operations/troubleshooting.md) for a specific symptom.

The software uses the Apache 2.0 license. Market data remains subject to each source's terms.
