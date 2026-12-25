"""Massive reference tickers: one record per ticker, listed or last delisted."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date

import polars as pl
from equitylake_core.source import Request

from usequity.sources.massive import NAME, next_page

TICKERS_URL = "https://api.massive.com/v3/reference/tickers"


def listing_request(day: date, symbol: str, *, active: bool = True) -> Request:
    """Single-ticker evidence for a specific session."""
    kind, state = ("listing", "true") if active else ("delisted", "false")
    return Request(
        NAME,
        f"{kind}/{day}/{symbol}",
        TICKERS_URL,
        (("market", "stocks"), ("active", state), ("date", str(day)), ("ticker", symbol)),
    )


def listing_mic(row: dict, *, active: bool = True) -> str | None:
    """The primary exchange of a US listing in the requested directory."""
    mic = row.get("primary_exchange")
    if (
        row.get("market") == "stocks"
        and row.get("locale") == "us"
        and row.get("active") is active
        and isinstance(mic, str)
        and mic
    ):
        return mic
    return None


def parse_listing(
    body: bytes, symbol: str, *, terminal: tuple[date, str] | None = None
) -> str | None:
    """An inactive listing is usable only on its identified class's final day."""
    data = json.loads(body)
    if not isinstance(data, dict) or data.get("status") != "OK" or data.get("next_url"):
        return None
    rows = data.get("results")
    if not isinstance(rows, list) or len(rows) != 1 or data.get("count", 1) != 1:
        return None
    row = rows[0]
    if not isinstance(row, dict) or row.get("ticker") != symbol:
        return None
    if terminal is not None:
        day, identity = terminal
        if not identity or row.get("share_class_figi") != identity:
            return None
        if row.get("delisted_utc") != f"{day}T00:00:00Z":
            return None
    return listing_mic(row, active=terminal is None)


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


def listings_request(day: date) -> Request:
    """First page of the US stock directory as of the session, irrespective of capture date."""
    return replace(tickers_request(True).with_params(date=str(day)), key=f"listings/{day}")


class ReferenceList:
    """The listed tickers and the delisted ones: one paged request each.

    About forty requests on the free plan, a few minutes, so the step does not
    report each page. Pages follow the line's ``next_url``.
    """

    def plan(self, gaps: pl.DataFrame) -> list[Request]:
        del gaps
        return [
            replace(tickers_request(True), cells=(("active", ""),)),
            replace(tickers_request(False), cells=(("inactive", ""),)),
        ]

    def following(self, request: Request, body: bytes, earlier: list[bytes]) -> Request | None:
        return next_page(request, body)

    def parse(self, request: Request, body: bytes) -> pl.DataFrame:
        rows = parse_tickers(body)
        return pl.DataFrame(rows) if rows else pl.DataFrame()


def parse_tickers(body: bytes) -> list[dict]:
    """The records of one page of the reference list, as the vendor names their fields."""
    return list(json.loads(body).get("results") or [])
