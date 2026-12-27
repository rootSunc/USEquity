"""``useq mcp``: the lake as read-only tools for an AI agent, over stdio.

The descriptions are what an agent reads before any data, so the two rules
that give confident wrong answers when missed (prices are unadjusted unless
asked; SEC figures need ``as_of``) are said in them, not only in
``describe_lake``.
"""

from __future__ import annotations

from pathlib import Path

from usequity.mcp import protocol, realtime, tools
from usequity.mcp.protocol import Server, Tool
from usequity.query.adjust import ADJUST_MODES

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
        "point-in-time), the last `useq check` verdict, and the universe names. Use the "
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
        "Daily bars of US stocks and ETFs. PRICES ARE STORED UNADJUSTED: pass adjust='split' "
        "(alias 'qfq') to match today's quote levels, 'backward' (alias 'hfq') for first-bar "
        "scale across time, or 'total_return' to reinvest dividends — otherwise a split reads as "
        "a crash. universe keeps only that day's members (listed_common, listed_etf, liquid, "
        "market_cap) for cross-sections without survivorship bias. Without symbols, the window "
        "is at most a month: rank and aggregate with run_sql. include_now adds today's session "
        "from the live quote."
    ),
    "query_fundamentals": (
        "Standardised financial statement items from SEC XBRL, point-in-time. `as_of` is "
        "REQUIRED and is what prevents look-ahead: only figures accepted by SEC on or before "
        "that New York day or at the exact timestamp with offset, in the version current then."
    ),
    "query_dataset": (
        "Read any other dataset by window and symbol: returns, corporate_actions, "
        "security_events, filings, cover_pages, shares_outstanding, issuers, securities and "
        "the rest (describe_lake lists them). Without symbols a dated dataset reads at most "
        "a month. Use run_sql to aggregate. For short_volume, supply exact ticker case "
        "because TpC and TPC are different securities."
    ),
    "run_sql": (
        "One read-only DuckDB SELECT over every dataset, each a view under its own name. Use "
        "it for ranking, aggregation and joins. Adjusted bars are table macros returning what "
        "query_bars does: daily_bars_hfq, daily_bars_qfq and daily_bars_total_return("
        "start_date, end_date, symbols := ['AAPL']); use them rather than joining adj_factors "
        "yourself. The views hold stored rows: no point-in-time cut, so filter SEC tables on "
        "accepted_at yourself, or read `{dataset}_as_of(as_of)` for a dataset that "
        "declares when its rows became known. Membership is "
        "`members(universe, start_date, end_date)` or `{universe}_members`, "
        "with universe listed_common, listed_etf, liquid or market_cap. Single SELECT only."
    ),
    "get_quote": (
        "CURRENT prices, fetched from Alpaca now and not stored: what no lake holds. Tickers "
        "or company names, at most 80. Check `session`: when it is not live these are the "
        "last session's prices, and `warnings` says so. During the session the live price is "
        "IEX's (one venue); rows from alpaca_delayed are 15 minutes behind and is_stale. Use "
        "query_bars for anything before today."
    ),
    "get_market_snapshot": (
        "A whole board's current quotes (all common stocks, nasdaq, nyse, amex, etf), ranked "
        "by one column (pct_change, volume, amount, total_mcap...), the first `top` rows (at "
        "most 200). Fetched now, not stored; same session rules as get_quote."
    ),
    "get_intraday": (
        "One symbol's minute line for the session (04:00-20:00 New York), in bars of `every` "
        "minutes, labelled by the minute each ends. Fetched now, not stored. Outside the "
        "session it is the last session's."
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
            "adjust": {"type": "string", "enum": list(ADJUST_MODES)},
            "universe": {"type": "string", "enum": sorted(tools.UNIVERSES)},
            "limit": _LIMIT,
            "offset": _OFFSET,
            "include_now": {
                "type": "boolean",
                "description": "With symbols: append the current session so far, from the "
                "live quote (origin='realtime'), adjusted the way the lake will adjust it. "
                "Not with universe.",
            },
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
    "get_quote": {
        "type": "object",
        "properties": {
            "symbols": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Tickers or company names, e.g. ['AAPL', 'BRK.B'] (at most 80).",
            }
        },
        "required": ["symbols"],
    },
    "get_market_snapshot": {
        "type": "object",
        "properties": {
            "board": {"type": "string", "enum": list(realtime.BOARDS)},
            "sort": {"type": "string", "description": "A numeric column; default pct_change."},
            "descending": {"type": "boolean", "description": "Largest first (default true)."},
            "top": {"type": "integer", "description": "Rows to return (default 20, cap 200)."},
        },
    },
    "get_intraday": {
        "type": "object",
        "properties": {
            "symbol": {"type": "string", "description": "One ticker, e.g. 'AAPL'."},
            "every": {"type": "integer", "enum": list(realtime.EVERY)},
        },
        "required": ["symbol"],
    },
}

INSTRUCTIONS = (
    "A local lake of US stock and ETF data: daily bars, corporate actions, security "
    "identity across ticker changes, and SEC filings and financials point-in-time. Call "
    "describe_lake first. Prefer run_sql for anything that aggregates. get_quote, "
    "get_market_snapshot and get_intraday give current prices, fetched now and not stored."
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
