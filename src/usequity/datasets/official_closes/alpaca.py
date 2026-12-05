"""Alpaca trades: the closing prints a session's official close is picked from."""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from dataclasses import replace
from datetime import UTC, datetime

import polars as pl
from equitylake_core.source import Request

from usequity.sources.alpaca import NAME, PAGE_ROWS, SYMBOLS_PER_REQUEST, next_page

TRADES_URL = "https://data.alpaca.markets/v2/stocks/trades"
#: The conditions of a closing print: the listing auction's cross (``6``) and a
#: market center's official close (``M``, in the data from 2021-06-10 on).
CLOSING_CONDITIONS = frozenset({"6", "M"})
PRINTS_SCHEMA = {
    "symbol": pl.String,
    "at": pl.Datetime("us", "UTC"),
    "price": pl.Float64,
    "size": pl.Float64,
    "venue": pl.String,
    "conditions": pl.List(pl.String),
}


def trades_requests(
    symbols: Sequence[str], start: datetime, end: datetime, *, chunk: int = SYMBOLS_PER_REQUEST
) -> Iterator[Request]:
    """Every trade of *symbols* from *start* to *end*, under the ticker of the day.

    Not archived: a session's closing minutes are some 200,000 trades, and
    Alpaca serves the same again.
    """
    ordered = sorted(set(symbols))
    stamp = lambda moment: moment.astimezone(UTC).isoformat().replace("+00:00", "Z")  # noqa: E731
    for number, at in enumerate(range(0, len(ordered), chunk)):
        yield Request(
            NAME,
            f"trades/{stamp(start)}/{stamp(end)}/{number}",
            TRADES_URL,
            (
                ("symbols", ",".join(ordered[at : at + chunk])),
                ("start", stamp(start)),
                ("end", stamp(end)),
                ("feed", "sip"),
                ("asof", "-"),
                ("limit", str(PAGE_ROWS)),
            ),
            archive=False,
        )


class ClosingPrints:
    """The closing prints of the symbols a gap frame names, over one window.

    The window is the step's (the close, plus the minutes prints still arrive),
    not one cell. One request covers up to ``SYMBOLS_PER_REQUEST`` symbols and
    is not archived: the closing minutes are large, and Alpaca serves them
    again. Pages follow ``next_page``.
    """

    def __init__(self, start: datetime, end: datetime, *, chunk: int = SYMBOLS_PER_REQUEST):
        self.start, self.end, self.chunk = start, end, chunk

    def plan(self, gaps: pl.DataFrame) -> list[Request]:
        symbols = sorted({entity for entity in gaps["entity"].to_list() if entity})
        cells: dict[str, list[tuple[str, str]]] = {}
        for period, entity in gaps.iter_rows():
            if entity:
                cells.setdefault(entity, []).append((period, entity))
        planned = []
        for request in trades_requests(symbols, self.start, self.end, chunk=self.chunk):
            asked = dict(request.params)["symbols"].split(",")
            owned = tuple(cell for symbol in asked for cell in cells.get(symbol, ()))
            planned.append(replace(request, cells=owned))
        return planned

    def following(self, request: Request, body: bytes, earlier: list[bytes]) -> Request | None:
        """The next page. ``earlier`` is unused: this body's token is the whole instruction."""
        return next_page(request, body)

    def parse(self, request: Request, body: bytes) -> pl.DataFrame:
        """One page, closing conditions only. ``request`` names the cells."""
        return parse_closing_prints(body)


def parse_closing_prints(body: bytes) -> pl.DataFrame:
    """The trades of one page that carry a closing condition (``CLOSING_CONDITIONS``)."""
    rows = [
        {
            "symbol": symbol,
            "at": datetime.fromisoformat(trade["t"].replace("Z", "+00:00")),
            "price": float(trade["p"]),
            "size": float(trade["s"]),
            "venue": trade.get("x"),
            "conditions": [c for c in trade.get("c") or [] if c.strip()],
        }
        for symbol, trades in (json.loads(body).get("trades") or {}).items()
        for trade in trades
        if CLOSING_CONDITIONS & set(trade.get("c") or [])
    ]
    return pl.DataFrame(rows, schema=PRINTS_SCHEMA)
