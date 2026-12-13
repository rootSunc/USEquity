"""Alpaca daily bars: one request per batch of tickers, parsed a page at a time.

Bars are asked for with ``asof=-``, which turns Alpaca's symbol mapping off: a
bar comes back under the ticker the security traded under that day, which is
the lake's key. With the default, history is stitched onto today's ticker
(``META`` would return Facebook's 2016 bars).
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import polars as pl
from equitylake_core.source import Request

from usequity.sources.alpaca import NAME, PAGE_ROWS, SYMBOLS_PER_REQUEST, next_page

BARS_URL = "https://data.alpaca.markets/v2/stocks/bars"

BARS_SCHEMA = {
    "trade_date": pl.Date,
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


class AlpacaBars:
    """Alpaca's daily bars for the symbols a gap frame names, over one window.

    A gap's ``entity`` is the ticker and its ``period`` is a session the
    request answers. The window is the step's, not one cell: a daily run asks
    one session and a backfill asks a month, and one request covers up to
    ``SYMBOLS_PER_REQUEST`` symbols for that whole window. Pages follow the
    line's ``next_page``; earlier pages do not change what the next one asks.
    """

    def __init__(
        self,
        start: date,
        end: date,
        *,
        now: datetime | None = None,
        chunk: int = SYMBOLS_PER_REQUEST,
    ):
        self.start, self.end, self.now, self.chunk = start, end, now, chunk

    def plan(self, gaps: pl.DataFrame) -> list[Request]:
        symbols = sorted({entity for entity in gaps["entity"].to_list() if entity})
        cells: dict[str, list[tuple[str, str]]] = {}
        for period, entity in gaps.iter_rows():
            if entity:
                cells.setdefault(entity, []).append((period, entity))
        planned = []
        for request in bars_requests(symbols, self.start, self.end, chunk=self.chunk, now=self.now):
            asked = dict(request.params)["symbols"].split(",")
            owned = tuple(cell for symbol in asked for cell in cells.get(symbol, ()))
            planned.append(replace(request, cells=owned))
        return planned

    def following(self, request: Request, body: bytes, earlier: list[bytes]) -> Request | None:
        """The next page. ``earlier`` is unused: this body's token is the whole instruction."""
        return next_page(request, body)

    def parse(self, request: Request, body: bytes) -> pl.DataFrame:
        """One page. ``request`` names the cells; the symbols are in the body."""
        return parse_bars(body)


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
