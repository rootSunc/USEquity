"""The tools an agent gets over a US lake, cut by question shape as CNEquity's are.

Describe the lake, resolve a name to a ticker, read bars, read fundamentals
point-in-time, read any other dataset, aggregate in SQL: six tools, with the
dataset an argument, and three for current prices (:mod:`usequity.mcp.realtime`), under CNEquity's names and arguments so an agent that
knows one lake knows the other. Each is a plain function over a lake; the
protocol is :mod:`usequity.mcp.protocol`.

Rows come back columnar (``columns`` + ``rows``), at most ``MAX_LIMIT`` of
them, always with the true ``total`` and ``truncated``: an agent handed 200
of 4,300 rows and told nothing else averages them and calls it the market.
"""

from __future__ import annotations

import math
import os
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb
import polars as pl
from equitylake_core.read import as_of_moment

from usequity import open_lake
from usequity.mcp.protocol import ToolError
from usequity.mcp.realtime import tools as realtime_tools
from usequity.mcp.realtime import with_now
from usequity.query.adjust import normalize_adjust
from usequity.query.sql import views
from usequity.query.universe import NAMES as UNIVERSES

DEFAULT_LIMIT = 200
MAX_LIMIT = 2000
#: A read without a symbol list covers at most this many days; wider is run_sql's.
WIDE_DAYS = 31

#: What makes an answer correct, said before any data is read.
CONTRACT = (
    "daily_bars prices are stored UNADJUSTED: pass adjust='split' (alias 'qfq', latest-bar "
    "scale), 'backward' (alias 'hfq', first-bar scale), or 'total_return' (dividends "
    "reinvested) to compare across time, or a split reads as a crash.",
    "`symbol` is the ticker of that day. A symbols argument names securities: ['META'] "
    "returns Meta's rows from when it traded as FB too, and none of an earlier security "
    "that used the ticker. security_id is the stable key.",
    "SEC tables (filings, financial_facts, fundamentals, cover_pages, shares_outstanding, "
    "insider_transactions, insider_owners, insider_footnotes, institutional_holdings, "
    "institutional_reports, fails_to_deliver) "
    "are point-in-time: query_fundamentals needs as_of, and returns only what was accepted "
    "by then, in the version current then.",
    "Coverage is what this lake holds, not what happened: use each dataset's first and "
    "last day to tell 'no data here' from 'no event'. The universe is US-listed common "
    "stocks and ETFs; preferreds, warrants, rights and units are not covered.",
    "returns.ret is the CRSP-style total return, with a delisting return on the last bar "
    "where one is known; prefer it to computing returns from prices.",
)


def _scalar(value: Any) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        return None  # strict JSON has no NaN
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def page(frame: pl.DataFrame, limit: int, offset: int = 0, total: int | None = None) -> dict:
    """Columnar rows of *frame* from *offset*, with the honest total beside them."""
    if total is None:
        total, rows = frame.height, frame.slice(offset, limit)
    else:
        rows = frame  # already the page
    payload: dict[str, Any] = {
        "columns": rows.columns,
        "rows": [[_scalar(value) for value in row] for row in rows.iter_rows()],
        "returned": rows.height,
        "total": total,
        "offset": offset,
        "truncated": offset + rows.height < total,
    }
    if payload["truncated"]:
        payload["note"] = (
            f"{total} rows matched, {rows.height} returned. Raise `limit`, page with "
            "`offset`, or use `run_sql`: do not treat this page as the full result."
        )
    return payload


def _limit(limit: Any) -> int:
    if limit is None:
        return DEFAULT_LIMIT
    try:
        return max(1, min(int(limit), MAX_LIMIT))
    except (TypeError, ValueError) as exc:
        raise ToolError(f"limit must be an integer, got {limit!r}") from exc


def _symbols(value: Any, *, case_sensitive: bool = False) -> list[str] | None:
    if value in (None, [], ""):
        return None
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, list):
        raise ToolError(f"symbols must be a list of strings, got {type(value).__name__}")
    names = [str(symbol).strip() for symbol in value if str(symbol).strip()]
    if not case_sensitive:
        names = [name.upper() for name in names]
    return names or None


def _day(value: Any, name: str) -> date | None:
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise ToolError(f"{name} must be YYYY-MM-DD, got {value!r}") from exc


def _narrow(dataset: str, start, end, symbols) -> None:
    """Refuse a read of every symbol over a long window: it is run_sql's."""
    if symbols is not None:
        return
    if start is None or (end or date.today()) - start > timedelta(days=WIDE_DAYS):
        raise ToolError(
            f"reading {dataset} for every symbol needs start/end at most {WIDE_DAYS} days "
            "apart; pass symbols, or aggregate with run_sql, which pages inside DuckDB"
        )


def _read(lake, dataset: str, **options) -> pl.DataFrame:
    try:
        return lake.load(dataset, **options)
    except ValueError as exc:
        raise ToolError(str(exc)) from exc


def make(root: Path) -> dict[str, Callable[..., Any]]:
    """The tools over the lake at *root*, by name."""
    lake = open_lake(root)

    def describe_lake(include_empty: bool = False) -> dict:
        from usequity.diagnostics import verify

        datasets = []
        with views(lake) as found:
            for name in lake.registry.names():
                spec = lake.registry[name]
                held = name in found.datasets
                if not held and not include_empty:
                    continue
                entry: dict[str, Any] = {
                    "dataset": name,
                    "description": spec.description,
                    "key": list(spec.key),
                    "date_col": spec.time,
                    "point_in_time": spec.available is not None,
                    "has_data": held,
                }
                if held:
                    time = f', min("{spec.time}"), max("{spec.time}")' if spec.time else ""
                    counted = found.con.execute(f'SELECT count(*){time} FROM "{name}"').fetchone()
                    entry["rows"] = int(counted[0])
                    if spec.time:
                        entry["coverage_start"] = _scalar(counted[1])
                        entry["coverage_end"] = _scalar(counted[2])
                datasets.append(entry)
            snapshot = found.snapshot
        checked = verify.saved(lake.root)
        return {
            "lake": str(lake.root),
            "snapshot": snapshot,
            "contract": list(CONTRACT),
            "last_check": None
            if checked is None
            else {
                "at": checked["at"],
                "snapshot": checked.get("snapshot"),
                **verify.freshness(checked.get("snapshot"), snapshot),
                "failed": [
                    item["check"] for item in checked["findings"] if item["severity"] == "error"
                ],
                "warned": [
                    item["check"] for item in checked["findings"] if item["severity"] == "warning"
                ],
            },
            "universes": sorted(UNIVERSES),
            "datasets": datasets,
        }

    def resolve_symbol(query: str, limit: int | None = None) -> dict:
        text = str(query or "").strip()
        if not text:
            raise ToolError("query must name a ticker or a company")
        wanted = pl.col("symbol").str.starts_with(text.upper()) | pl.col("name").str.contains(
            f"(?i){_escape(text)}"
        )
        found = (
            _read(lake, "security_attributes", where=wanted)
            .select("symbol", "name", "security_id", "start_date", "end_date", "exchange", "status")
            .with_columns(exact=pl.col("symbol") == text.upper())
            .sort(["exact", "end_date"], descending=True, nulls_last=False)
            .drop("exact")
        )
        return page(found, _limit(limit))

    def query_bars(
        symbols: list[str] | None = None,
        start: str | None = None,
        end: str | None = None,
        adjust: str | None = None,
        universe: str | None = None,
        limit: int | None = None,
        offset: int = 0,
        include_now: bool = False,
    ) -> dict:
        first, last, named = _day(start, "start"), _day(end, "end"), _symbols(symbols)
        adjust = normalize_adjust(adjust)
        if include_now:
            if universe:
                raise ToolError(
                    "include_now cannot honour universe: today's membership is not known until "
                    "the lake updates. Drop one of the two."
                )
            if not named:
                raise ToolError("include_now needs symbols: it fetches one quote per symbol")
        _narrow("daily_bars", first, last, named)
        frame = _read(
            lake,
            "daily_bars",
            start=first,
            end=last,
            symbols=named,
            adjust=adjust,
            universe=universe,
        )
        added = 0
        if include_now:
            frame, added = with_now(root, frame, named, adjust=adjust, start=first, end=last)
        payload = page(frame.sort("symbol", "trade_date"), _limit(limit), int(offset))
        if added:
            payload["realtime_rows"] = added
            payload["realtime_note"] = (
                f"{added} row(s) with origin='realtime' are the current session so far, from "
                "the consolidated tape 15 minutes behind: close is the regular session's latest "
                "price, volume a running total. The lake replaces them after its daily sync."
            )
        return payload

    def query_fundamentals(
        as_of: str,
        symbols: list[str] | None = None,
        items: list[str] | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> dict:
        if not as_of:
            raise ToolError("as_of is required: a New York date or a timestamp with offset")
        try:
            moment = as_of_moment(as_of)
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        where = None if not items else pl.col("item").is_in([str(item) for item in items])
        frame = _read(lake, "fundamentals", as_of=moment, symbols=_symbols(symbols), where=where)
        return page(frame, _limit(limit), int(offset))

    def query_dataset(
        dataset: str,
        start: str | None = None,
        end: str | None = None,
        symbols: list[str] | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> dict:
        if dataset not in lake.registry.names():
            raise ToolError(f"no dataset {dataset!r}; describe_lake lists them")
        spec = lake.registry[dataset]
        first, last = _day(start, "start"), _day(end, "end")
        named = _symbols(symbols, case_sensitive=dataset == "short_volume")
        if spec.time is not None and dataset not in ("trading_calendar",):
            _narrow(dataset, first, last, named)
        options: dict[str, Any] = {"start": first, "end": last} if spec.time else {}
        if named is not None:
            options["symbols"] = named
        return page(_read(lake, dataset, **options), _limit(limit), int(offset))

    def run_sql(sql: str, limit: int | None = None) -> dict:
        text = _guard(sql)
        rows = _limit(limit)
        try:
            with views(lake) as found:
                _lock(found.con, lake.root)
                relation = found.con.sql(text)
                frame = pl.from_arrow(relation.limit(rows).to_arrow_table())
                total = int(relation.aggregate("count(*)").limit(1).fetchall()[0][0])
        except duckdb.Error as exc:
            raise ToolError(f"query failed: {exc}") from exc
        return {**page(frame, rows, total=total), "sql": text}

    return {
        "describe_lake": describe_lake,
        "resolve_symbol": resolve_symbol,
        "query_bars": query_bars,
        "query_fundamentals": query_fundamentals,
        "query_dataset": query_dataset,
        "run_sql": run_sql,
        **realtime_tools(root),
    }


def _escape(text: str) -> str:
    import re

    return re.escape(text)


def _guard(sql: Any) -> str:
    """Exactly one SELECT, by DuckDB's own parser (a comment can hide a second statement)."""
    text = str(sql or "").strip()
    if not text:
        raise ToolError("sql must be a non-empty query")
    try:
        statements = duckdb.extract_statements(text)
    except duckdb.Error as exc:
        raise ToolError(f"could not parse SQL: {exc}") from exc
    if len(statements) != 1:
        raise ToolError(f"expected one statement, got {len(statements)}: send a single SELECT")
    if statements[0].type != duckdb.StatementType.SELECT:
        raise ToolError(
            f"only SELECT is allowed, got {statements[0].type.name}: this tool reads the lake"
        )
    return text


def _lock(con: duckdb.DuckDBPyConnection, root: Path) -> None:
    """Let the agent's SQL read the lake's data files and nothing else on the machine.

    The catalog is read-only, which does not stop a table function reading a
    file (``lake.toml`` holds API keys) or the network. Only ``data/`` stays
    reachable (and the attached catalog), and the settings are locked so the
    query cannot turn them back on.
    """
    con.execute("SET allowed_directories = ?", [[os.path.join(str(root / "data"), "")]])
    con.execute("SET enable_external_access = false")
    con.execute("SET autoinstall_known_extensions = false")
    con.execute("SET autoload_known_extensions = false")
    con.execute("SET lock_configuration = true")
