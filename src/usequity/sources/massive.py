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

from usequity.sources import Info

NAME = "massive"
INFO = Info(
    name=NAME,
    title="Massive (formerly Polygon)",
    url="https://massive.com/",
    official=True,
    redistributable=False,
    credentials={"api_key": "MASSIVE_API_KEY"},
    # The free plan allows 5 requests a minute.
    min_interval=13.0,
    limits="5 requests a minute; prices two years back",
    headers=lambda values: {"Authorization": f"Bearer {values['api_key']}"},
)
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


def next_reference_page(request: Request, body: bytes) -> Request | None:
    """The page after *body*: the vendor hands out its whole address."""
    following = json.loads(body).get("next_url")
    if not following:
        return None
    base = request.key.split("#")[0]
    page = int(request.key.partition("#")[2] or 1) + 1
    return Request(NAME, f"{base}#{page}", following)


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
