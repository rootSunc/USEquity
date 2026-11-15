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
