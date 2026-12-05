"""Massive reference tickers: one record per ticker, listed or last delisted."""

from __future__ import annotations

import json

from equitylake_core.source import Request

from usequity.sources.massive import NAME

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


def parse_tickers(body: bytes) -> list[dict]:
    """The records of one page of the reference list, as the vendor names their fields."""
    return list(json.loads(body).get("results") or [])
