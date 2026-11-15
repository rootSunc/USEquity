"""Massive (formerly Polygon): one request returns a whole session of the market.

The free plan reaches two years back at five requests a minute. Here it says
which symbols traded on a day and gives a second opinion on their prices; the
stored bars come from Alpaca, whose history is one definition back to 2016.
"""

from __future__ import annotations

import json
from datetime import date

import polars as pl
from equitylake_core.source import Request

NAME = "massive"
GROUPED_URL = "https://api.massive.com/v2/aggs/grouped/locale/us/market/stocks/{day}"

GROUPED_SCHEMA = {
    "symbol": pl.String,
    "open": pl.Float64,
    "high": pl.Float64,
    "low": pl.Float64,
    "close": pl.Float64,
}


def grouped_request(day: date) -> Request:
    """Every listed symbol's unadjusted bar for *day*."""
    return Request(
        NAME,
        f"grouped/{day}",
        GROUPED_URL.format(day=day.isoformat()),
        (("adjusted", "false"), ("include_otc", "false")),
    )


def parse_grouped(body: bytes) -> pl.DataFrame:
    """Symbol and prices of each bar in a grouped response, in the vendor's own spelling."""
    rows = [
        (item["T"], item.get("o"), item.get("h"), item.get("l"), item.get("c"))
        for item in json.loads(body).get("results") or []
    ]
    return pl.DataFrame(rows, schema=GROUPED_SCHEMA, orient="row")


TICKERS_URL = "https://api.massive.com/v3/reference/tickers"


def tickers_request(active: bool) -> Request:
    """The first page of the reference list: the listed tickers, or the delisted ones."""
    state = "true" if active else "false"
    return Request(
        NAME,
        f"tickers/{state}",
        TICKERS_URL,
        (
            ("market", "stocks"),
            ("active", state),
            ("limit", "1000"),
            ("order", "asc"),
            ("sort", "ticker"),
        ),
    )


def next_tickers_page(request: Request, body: bytes) -> Request | None:
    """The page after *body*: the vendor hands out its whole address."""
    following = json.loads(body).get("next_url")
    if not following:
        return None
    base = request.key.split("#")[0]
    page = int(request.key.partition("#")[2] or 1) + 1
    return Request(NAME, f"{base}#{page}", following)


def parse_tickers(body: bytes) -> list[dict]:
    """The records of one page of the reference list, as the vendor names their fields."""
    return list(json.loads(body).get("results") or [])
