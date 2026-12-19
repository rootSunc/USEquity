"""``usequity mcp``: the lake as read-only tools for an AI agent, over stdio.

The descriptions are what an agent reads before any data, so the two rules
that give confident wrong answers when missed (prices are unadjusted unless
asked; SEC figures need ``as_of``) are said in them, not only in
``describe_lake``.
"""

from __future__ import annotations

from pathlib import Path

from usequity.mcp import protocol, tools
from usequity.mcp.protocol import Server, Tool

__all__ = ["serve", "server"]

_LIMIT = {
    "type": "integer",
    "description": f"Max rows to return (default {tools.DEFAULT_LIMIT}, cap {tools.MAX_LIMIT}). "
    "Responses always report the true total and set `truncated`.",
}
_OFFSET = {"type": "integer", "description": "Rows to skip, for paging with `limit`."}
_SYMBOLS = {
    "type": "array",
    "items": {"type": "string"},
    "description": "Tickers, e.g. ['AAPL', 'BRK.B']. Each names the security that holds it now "
    "(or held it last), read through every ticker it had. Use resolve_symbol for a company name.",
}
_START = {"type": "string", "description": "Inclusive start date, YYYY-MM-DD."}
_END = {"type": "string", "description": "Inclusive end date, YYYY-MM-DD."}

_DESCRIPTIONS = {
    "describe_lake": (
        "START HERE. What this lake holds (every dataset, its rows and first and last day), "
        "the rules that make an answer correct (adjustment, tickers versus securities, "
        "point-in-time), the last `usequity check` verdict, and the universe names. Use the "
        "coverage to tell 'this lake has no such data' from 'this did not happen'. Then: "
        "resolve_symbol for names, query_bars for prices, query_fundamentals for financials, "
        "query_dataset for everything else, run_sql to aggregate."
    ),
    "resolve_symbol": (
        "Find tickers by company name or ticker prefix ('apple', 'AAP'). Returns each "
        "ticker interval with its security_id and dates; delisted ones are included. Several "
        "rows mean the query is ambiguous: pick by name and dates before querying."
    ),
    "query_bars": (
        "Daily bars of US stocks and ETFs. PRICES ARE STORED UNADJUSTED: pass adjust='hfq' "
        "for any comparison across time, or a split reads as a crash; 'qfq' matches today's "
        "quote levels; 'total_return' reinvests dividends. universe keeps only that day's "
        "members (listed_common, listed_etf, liquid, market_cap) for cross-sections without "
        "survivorship bias. Without symbols, the window is at most a month: rank and "
        "aggregate with run_sql."
    ),
    "query_fundamentals": (
        "Standardised financial statement items from SEC XBRL, point-in-time. `as_of` is "
        "REQUIRED and is what prevents look-ahead: only figures accepted by SEC on or before "
        "that day, in the version current then. For a historical study pass the day studied, "
        "never today."
    ),
    "query_dataset": (
        "Read any other dataset by window and symbol: returns, corporate_actions, "
        "security_events, filings, cover_pages, shares_outstanding, issuers, securities and "
        "the rest (describe_lake lists them). Without symbols a dated dataset reads at most "
        "a month; use run_sql to aggregate."
    ),
    "run_sql": (
        "One read-only DuckDB SELECT over every dataset, each a view under its own name. Use "
        "it for ranking, aggregation and joins. Adjusted bars are table macros returning what "
        "query_bars does: daily_bars_hfq, daily_bars_qfq and daily_bars_total_return("
        "start_date, end_date, symbols := ['AAPL']); use them rather than joining adj_factors "
        "yourself. The views hold stored rows: no point-in-time cut, so filter SEC tables on "
        "accepted_at yourself. Single SELECT only."
    ),
}

_SCHEMAS = {
    "describe_lake": {
        "type": "object",
        "properties": {
            "include_empty": {
                "type": "boolean",
                "description": "Also list datasets with no rows yet.",
            }
        },
    },
    "resolve_symbol": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Company name fragment or ticker prefix."},
            "limit": _LIMIT,
        },
        "required": ["query"],
    },
    "query_bars": {
        "type": "object",
        "properties": {
            "symbols": _SYMBOLS,
            "start": _START,
            "end": _END,
            "adjust": {"type": "string", "enum": ["hfq", "qfq", "total_return"]},
            "universe": {"type": "string", "enum": sorted(tools.UNIVERSES)},
            "limit": _LIMIT,
            "offset": _OFFSET,
        },
    },
    "query_fundamentals": {
        "type": "object",
        "properties": {
            "as_of": {"type": "string", "description": "YYYY-MM-DD knowledge cutoff."},
            "symbols": _SYMBOLS,
            "items": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Item names, e.g. ['revenue', 'net_income']; omit for all.",
            },
            "limit": _LIMIT,
            "offset": _OFFSET,
        },
        "required": ["as_of"],
    },
    "query_dataset": {
        "type": "object",
        "properties": {
            "dataset": {"type": "string", "description": "A dataset name from describe_lake."},
            "start": _START,
            "end": _END,
            "symbols": _SYMBOLS,
            "limit": _LIMIT,
            "offset": _OFFSET,
        },
        "required": ["dataset"],
    },
    "run_sql": {
        "type": "object",
        "properties": {
            "sql": {"type": "string", "description": "A single DuckDB SELECT."},
            "limit": _LIMIT,
        },
        "required": ["sql"],
    },
}

INSTRUCTIONS = (
    "A local lake of US stock and ETF data: daily bars, corporate actions, security "
    "identity across ticker changes, and SEC filings and financials point-in-time. Call "
    "describe_lake first. Prefer run_sql for anything that aggregates."
)


def server(root: Path) -> Server:
    from usequity.versions import installed

    handlers = tools.make(root)
    return Server(
        "usequity",
        installed("usequity"),
        INSTRUCTIONS,
        tuple(
            Tool(name, _DESCRIPTIONS[name], _SCHEMAS[name], handler)
            for name, handler in handlers.items()
        ),
    )


def serve(root: Path) -> None:
    protocol.serve_stdio(server(root))
