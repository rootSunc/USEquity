"""Alpaca spin-offs, under the tickers in use on the ex-date."""

from __future__ import annotations

import json
from datetime import date

import polars as pl
from equitylake_core.source import Request

from usequity.sources.alpaca import NAME

ACTIONS_URL = "https://data.alpaca.markets/v1/corporate-actions"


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
