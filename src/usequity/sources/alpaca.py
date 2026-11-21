"""Alpaca market data: consolidated (SIP) daily bars since 2016 on the free plan.

Bars are asked for with ``asof=-``, which turns Alpaca's symbol mapping off: a
bar comes back under the ticker the security traded under that day, which is
the lake's key. With the default, history is stitched onto today's ticker
(``META`` would return Facebook's 2016 bars).
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from datetime import date

import polars as pl
from equitylake_core.source import Request

from usequity.sources import Info

NAME = "alpaca"
INFO = Info(
    name=NAME,
    title="Alpaca market data",
    url="https://alpaca.markets/",
    official=True,
    redistributable=False,
    credentials={"api_key": "APCA_API_KEY_ID", "api_secret": "APCA_API_SECRET_KEY"},
    # The free plan allows 200 requests a minute.
    min_interval=0.35,
    limits="200 requests a minute; nothing from the last 15 minutes",
    headers=lambda values: {
        "APCA-API-KEY-ID": values["api_key"],
        "APCA-API-SECRET-KEY": values["api_secret"],
    },
)
BARS_URL = "https://data.alpaca.markets/v2/stocks/bars"
#: Symbols per request: a few thousand fit a URL, and a day of them fits a page.
SYMBOLS_PER_REQUEST = 1500
PAGE_ROWS = 10000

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


def bars_requests(
    symbols: Sequence[str], start: date, end: date, *, chunk: int = SYMBOLS_PER_REQUEST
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
                ("end", end.isoformat()),
                ("feed", "sip"),
                ("adjustment", "raw"),
                ("asof", "-"),
                ("limit", str(PAGE_ROWS)),
            ),
        )


def next_page(request: Request, body: bytes) -> Request | None:
    """The request for the page after *body*, if it names one."""
    token = json.loads(body).get("next_page_token")
    if not token:
        return None
    base = request.key.split("#")[0]
    page = int(request.key.partition("#")[2] or 1) + 1
    return Request(NAME, f"{base}#{page}", request.url, request.params).with_params(
        page_token=token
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


ACTIONS_URL = "https://data.alpaca.markets/v1/corporate-actions"


def name_changes_request(start: date, end: date) -> Request:
    """Every ticker change announced from *start* to *end*."""
    return Request(
        NAME,
        f"name_changes/{start}/{end}",
        ACTIONS_URL,
        (
            ("types", "name_change"),
            ("start", start.isoformat()),
            ("end", end.isoformat()),
            ("limit", "1000"),
        ),
    )


def spin_offs_request(start: date, end: date) -> Request:
    """Every spin-off with an ex-date from *start* to *end*."""
    return Request(
        NAME,
        f"spin_offs/{start}/{end}",
        ACTIONS_URL,
        (
            ("types", "spin_off"),
            ("start", start.isoformat()),
            ("end", end.isoformat()),
            ("limit", "1000"),
        ),
    )


SPIN_OFF_PAGE = {
    "symbol": pl.String,
    "ex_date": pl.Date,
    "new_symbol": pl.String,
    "new_shares": pl.Float64,
    "action_id": pl.String,
}


def parse_spin_offs(body: bytes) -> pl.DataFrame:
    """One page of spin-offs: each ``symbol`` share gets ``new_shares`` of ``new_symbol``.

    Both tickers are the ones in use on the ex-date. A record without both
    tickers, a date or positive rates is dropped.
    """
    records = (json.loads(body).get("corporate_actions") or {}).get("spin_offs") or []
    rows = [
        (
            record["source_symbol"],
            date.fromisoformat(record["ex_date"]),
            record["new_symbol"],
            record["new_rate"] / record["source_rate"],
            record.get("id"),
        )
        for record in records
        if record.get("source_symbol")
        and record.get("new_symbol")
        and record.get("ex_date")
        and (record.get("source_rate") or 0) > 0
        and (record.get("new_rate") or 0) > 0
    ]
    return pl.DataFrame(rows, schema=SPIN_OFF_PAGE, orient="row")


def parse_name_changes(body: bytes) -> list[dict]:
    """The name changes of one page: ``old_symbol``, ``new_symbol``, ``process_date``."""
    return list((json.loads(body).get("corporate_actions") or {}).get("name_changes") or [])
