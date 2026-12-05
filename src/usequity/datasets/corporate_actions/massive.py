"""Massive splits and cash dividends, in the vendor's own spelling of the ticker."""

from __future__ import annotations

import json
from datetime import date

import polars as pl
from equitylake_core.source import Request

from usequity.sources.massive import NAME

SPLITS_URL = "https://api.massive.com/v3/reference/splits"
DIVIDENDS_URL = "https://api.massive.com/v3/reference/dividends"

SPLIT_PAGE = {
    "vendor_symbol": pl.String,
    "ex_date": pl.Date,
    "split_from": pl.Float64,
    "split_to": pl.Float64,
    "action_id": pl.String,
}
DIVIDEND_PAGE = {
    "vendor_symbol": pl.String,
    "ex_date": pl.Date,
    "cash": pl.Float64,
    "currency": pl.String,
    "kind": pl.String,
    "action_id": pl.String,
}


def splits_request(since: date | None = None) -> Request:
    """The first page of stock splits, optionally from *since* on."""
    params = [("limit", "1000"), ("order", "asc"), ("sort", "execution_date")]
    if since is not None:
        params.append(("execution_date.gte", since.isoformat()))
    return Request(NAME, f"splits/{since or 'all'}", SPLITS_URL, tuple(params))


def dividends_request(since: date | None = None) -> Request:
    """The first page of cash dividends, optionally from *since* on."""
    params = [("limit", "1000"), ("order", "asc"), ("sort", "ex_dividend_date")]
    if since is not None:
        params.append(("ex_dividend_date.gte", since.isoformat()))
    return Request(NAME, f"dividends/{since or 'all'}", DIVIDENDS_URL, tuple(params))


def _dated(rows: list[dict], day_field: str) -> list[dict]:
    return [row for row in rows if row.get("ticker") and row.get(day_field)]


def parse_splits(body: bytes) -> pl.DataFrame:
    """One page of splits. ``split_from`` shares become ``split_to`` shares."""
    rows = _dated(json.loads(body).get("results") or [], "execution_date")
    return pl.DataFrame(
        {
            "vendor_symbol": [row["ticker"] for row in rows],
            "ex_date": [date.fromisoformat(row["execution_date"]) for row in rows],
            "split_from": [row.get("split_from") for row in rows],
            "split_to": [row.get("split_to") for row in rows],
            "action_id": [row.get("id") for row in rows],
        },
        schema=SPLIT_PAGE,
    )


def parse_dividends(body: bytes) -> pl.DataFrame:
    """One page of cash dividends, in the vendor's own spelling of the ticker."""
    rows = _dated(json.loads(body).get("results") or [], "ex_dividend_date")
    return pl.DataFrame(
        {
            "vendor_symbol": [row["ticker"] for row in rows],
            "ex_date": [date.fromisoformat(row["ex_dividend_date"]) for row in rows],
            "cash": [row.get("cash_amount") for row in rows],
            "currency": [row.get("currency") for row in rows],
            "kind": [row.get("dividend_type") for row in rows],
            "action_id": [row.get("id") for row in rows],
        },
        schema=DIVIDEND_PAGE,
    )
