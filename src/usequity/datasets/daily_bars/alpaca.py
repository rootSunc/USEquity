"""Alpaca daily bars: one request per batch of tickers, parsed a page at a time.

Bars are asked for with ``asof=-``, which turns Alpaca's symbol mapping off: a
bar comes back under the ticker the security traded under that day, which is
the lake's key. With the default, history is stitched onto today's ticker
(``META`` would return Facebook's 2016 bars).
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import polars as pl
from equitylake_core.source import Request

from usequity.sources.alpaca import NAME, PAGE_ROWS, SYMBOLS_PER_REQUEST

BARS_URL = "https://data.alpaca.markets/v2/stocks/bars"

BARS_SCHEMA = {
    "date": pl.Date,
    "symbol": pl.String,
    "open": pl.Float64,
    "high": pl.Float64,
    "low": pl.Float64,
    "close": pl.Float64,
    "volume": pl.Float64,
    "vwap": pl.Float64,
    "trades": pl.Int64,
}

#: The free plan refuses any request reaching into the last 15 minutes.
RECENT = timedelta(minutes=16)
_NEW_YORK = ZoneInfo("America/New_York")


def _until(end: date, now: datetime | None = None) -> str:
    """The ``end`` of a request for bars through *end*: that day's end in New York, never newer
    than ``RECENT`` ago. A bare date reads as the end of the day, which on the day itself is
    in the future and makes the free plan refuse the whole request (HTTP 403)."""
    last = datetime.combine(end + timedelta(days=1), time(0), _NEW_YORK) - timedelta(seconds=1)
    cap = (now or datetime.now(UTC)) - RECENT
    return min(last.astimezone(UTC), cap).isoformat().replace("+00:00", "Z")


def bars_requests(
    symbols: Sequence[str],
    start: date,
    end: date,
    *,
    chunk: int = SYMBOLS_PER_REQUEST,
    now: datetime | None = None,
) -> Iterator[Request]:
    """Unadjusted daily bars of *symbols* from *start* to *end*, both included."""
    ordered = sorted(set(symbols))
    for number, at in enumerate(range(0, len(ordered), chunk)):
        yield Request(
            NAME,
            f"bars/{start}/{end}/{number}",
            BARS_URL,
            (
                ("symbols", ",".join(ordered[at : at + chunk])),
                ("timeframe", "1Day"),
                ("start", start.isoformat()),
                ("end", _until(end, now)),
                ("feed", "sip"),
                ("adjustment", "raw"),
                ("asof", "-"),
                ("limit", str(PAGE_ROWS)),
            ),
        )


def parse_bars(body: bytes) -> pl.DataFrame:
    """The bars of one response page, one row per symbol per session."""
    rows = [
        (
            # A daily bar is stamped at midnight Eastern, so its UTC date is the session.
            date.fromisoformat(bar["t"][:10]),
            symbol,
            bar.get("o"),
            bar.get("h"),
            bar.get("l"),
            bar.get("c"),
            bar.get("v"),
            bar.get("vw"),
            bar.get("n"),
        )
        for symbol, bars in (json.loads(body).get("bars") or {}).items()
        for bar in bars
    ]
    return pl.DataFrame(rows, schema=BARS_SCHEMA, orient="row")
