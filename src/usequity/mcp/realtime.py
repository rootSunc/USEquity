"""Realtime quotes for an agent: ``get_quote``, ``get_market_snapshot`` and ``get_intraday``.

Under CNEquity's names, arguments and caps. These answer "what is it trading
at now", which no lake holds: every payload says it was fetched just now and
not stored, names the session and whether it is live, and when it is not says
so in a warning, so Friday's close read on a Saturday is not reported as a
live price. The caps are tighter than the Python API's: 80 symbols a call, a
board cut to 200 rows; an agent can loop, and Alpaca is the vendor the daily
bars depend on.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from equitylake_core.realtime import (
    Limits,
    RealtimeLimitError,
    RealtimeResult,
    RealtimeUnavailable,
    UnknownSymbol,
)

from usequity.mcp.protocol import ToolError

MAX_SYMBOLS = 80
MAX_TOP = 200
DEFAULT_TOP = 20
LIMITS = Limits(max_symbols=MAX_SYMBOLS, watch_symbols=0)
BOARDS = ("all", "nasdaq", "nyse", "amex", "etf")

#: What a row carries; the session, origin and fetch time are said once.
COLUMNS = (
    "symbol",
    "name",
    "last",
    "change",
    "pct_change",
    "open",
    "high",
    "low",
    "prev_close",
    "avg_price",
    "volume",
    "amount",
    "total_mcap",
    "quote_time",
    "is_stale",
    "source",
    "security_id",
)
UNITS = (
    "Fetched from Alpaca just now; not stored in the lake. Prices in US dollars, unadjusted; "
    "prev_close is the previous session's official close on today's price level (a split "
    "going ex today is applied; empty when the vendors disagree on the ratio). volume in "
    "shares, amount in dollars (vwap x volume), pct_change in percent, total_mcap in dollars "
    "from the latest filed share count. source alpaca is IEX, one venue, live: only its last "
    "price is given. alpaca_delayed is the full consolidated tape 15 minutes behind: "
    "during the session its rows are is_stale."
)
INTRADAY_COLUMNS = ("minute", "price", "avg_price", "volume", "amount", "source")
INTRADAY_UNITS = (
    "Fetched from Alpaca just now; not stored in the lake. One row per minute from 04:00 to "
    "20:00 New York time, labelled by the minute it ends. price is the bar's last price, "
    "avg_price the running average price since 04:00, volume (shares) and amount (dollars) "
    "the bar's own. alpaca (IEX) is one venue's trades; alpaca_delayed is the full tape and "
    "ends 15 minutes ago."
)
#: Minutes a bar of ``get_intraday`` may span.
EVERY = (1, 5, 15, 30, 60)


_held: dict[Path, Any] = {}
_lock = threading.Lock()


def _client(root: Path):
    """The tools' one client over the lake at *root*, opened on the first call."""
    from usequity.realtime import Client

    with _lock:
        if root not in _held:
            try:
                _held[root] = Client(root, limits=LIMITS)
            except ValueError as exc:
                raise ToolError(str(exc)) from exc
        return _held[root]


def with_now(root: Path, frame, symbols: list[str], *, adjust, start, end):
    """``query_bars``' *frame* plus each security's live session bar, and how many were added."""
    import polars as pl

    from usequity.realtime.bars import with_now as added

    if len(symbols) > MAX_SYMBOLS:
        raise ToolError(f"include_now fetches one quote per symbol: at most {MAX_SYMBOLS}")
    client = _client(root)
    marked = frame.with_columns(origin=pl.lit("lake"))
    try:
        resolved = list(dict.fromkeys(client._market.resolve(symbols)))
        out = added(client, marked, resolved, adjust=adjust, start=start, end=end)
    except (RealtimeUnavailable, UnknownSymbol) as exc:
        raise ToolError(f"include_now: no live quote ({exc})") from None
    return out, out.height - marked.height


def tools(root: Path) -> dict[str, Callable[..., Any]]:
    """The realtime tools over the lake at *root*: one client, opened on the first call."""

    def client():
        return _client(root)

    def get_quote(symbols: Any) -> dict:
        wanted = _symbols(symbols)
        if not wanted:
            raise ToolError("symbols is required: tickers such as 'AAPL', or company names")
        if len(wanted) > MAX_SYMBOLS:
            raise ToolError(
                f"at most {MAX_SYMBOLS} symbols per call, got {len(wanted)}; for a whole board "
                "use get_market_snapshot"
            )
        return _answer(lambda: client().quote_with_receipt(wanted), COLUMNS, UNITS)

    def get_market_snapshot(
        board: str | None = None,
        sort: str = "pct_change",
        descending: bool = True,
        top: int | None = None,
    ) -> dict:
        key = board or "all"
        if key not in BOARDS:
            raise ToolError(f"board must be one of {', '.join(BOARDS)}, got {board!r}")
        if sort not in COLUMNS or sort in ("symbol", "name", "source", "security_id"):
            raise ToolError(f"sort must be a numeric column such as pct_change, got {sort!r}")
        try:
            cut = DEFAULT_TOP if top is None else max(1, min(int(top), MAX_TOP))
        except (TypeError, ValueError):
            raise ToolError(f"top must be an integer, got {top!r}") from None

        def ask() -> RealtimeResult:
            return client().market_with_receipt(
                board=key, sort=sort, descending=bool(descending), top=cut
            )

        payload = _answer(ask, COLUMNS, UNITS)
        payload["board"] = key
        payload["sort"] = {"column": sort, "descending": bool(descending)}
        return payload

    def get_intraday(symbol: Any, every: int | None = None) -> dict:
        wanted = _symbols(symbol)
        if not wanted or len(wanted) != 1:
            raise ToolError("symbol is required: one ticker such as 'AAPL'")
        step = 1 if every is None else every
        if step not in EVERY:
            raise ToolError(f"every must be one of {', '.join(map(str, EVERY))}, got {every!r}")
        payload = _answer(
            lambda: client().intraday_with_receipt(wanted[0]),
            INTRADAY_COLUMNS,
            INTRADAY_UNITS,
            every=step,
        )
        payload["symbol"] = wanted[0]
        payload["every"] = step
        return payload

    return {
        "get_quote": get_quote,
        "get_market_snapshot": get_market_snapshot,
        "get_intraday": get_intraday,
    }


def _symbols(value: Any) -> list[str]:
    if value is None:
        return []
    items = [value] if isinstance(value, str) else list(value)
    return [str(item).strip() for item in items if str(item).strip()]


def _every(frame, step: int):
    """Minute bars merged into bars of *step* minutes, each labelled by its last minute."""
    import polars as pl

    if step == 1 or not frame.height:
        return frame
    return (
        frame.sort("minute")
        .group_by_dynamic("minute", every=f"{step}m", closed="right", label="right")
        .agg(
            pl.col("price").last(),
            pl.col("avg_price").last(),
            pl.col("volume").sum(),
            pl.col("amount").sum(),
            pl.col("source").last(),
        )
    )


def _answer(ask: Callable[[], RealtimeResult], columns, units: str, *, every: int = 1) -> dict:
    from usequity.mcp.tools import _scalar

    try:
        result = ask()
    except UnknownSymbol as exc:
        hint = f"; candidates: {', '.join(exc.candidates)}" if exc.candidates else ""
        raise ToolError(f"unknown symbol {exc.query!r}{hint}") from None
    except (RealtimeLimitError, ValueError) as exc:
        raise ToolError(str(exc)) from None
    except RealtimeUnavailable as exc:
        raise ToolError(f"no source answered: {exc}") from None
    frame = _every(result.frame, every)
    shown = [name for name in columns if name in frame.columns]
    receipt = result.receipt
    session = receipt.session
    return {
        "origin": "realtime",
        "units": units,
        "session": {"date": session.date.isoformat(), "state": session.state, "live": session.live},
        "asked_at": receipt.asked_at.isoformat(),
        "warnings": list(receipt.warnings),
        "columns": shown,
        "rows": [[_scalar(value) for value in row] for row in frame.select(shown).rows()],
        "missing": dict(receipt.missing),
        "precision": {column: dict(how) for column, how in receipt.precision.items()},
    }
