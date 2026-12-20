"""Massive reference tickers: one record per ticker, listed or last delisted."""

from __future__ import annotations

import json
from dataclasses import replace

import polars as pl
from equitylake_core.source import Request

from usequity.sources.massive import NAME, next_page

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
