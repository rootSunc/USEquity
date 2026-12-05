"""Massive grouped daily bars: one request, every symbol that traded that session."""

from __future__ import annotations

import json
from datetime import date

import polars as pl
from equitylake_core.source import Request

from usequity.sources.massive import NAME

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
    """Symbol and prices of each bar in a grouped response, in the vendor's own spelling.

    A row with no volume is left out: it carries no trade count and is no bar.
    Measured over 19 sessions (2026-11-05 to 12-01), such rows were exchange
    test issues and a fund's placeholder price on the day before its first
    trade (IVEA, 2026-11-24), which no tape source has a bar for.
    """
    rows = [
        (item["T"], item.get("o"), item.get("h"), item.get("l"), item.get("c"))
        for item in json.loads(body).get("results") or []
        if item.get("v")
    ]
    return pl.DataFrame(rows, schema=GROUPED_SCHEMA, orient="row")
