"""Alpaca name changes: the old ticker, the new one, and the date it changed."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date

import polars as pl
from equitylake_core.source import Request

from usequity.sources.alpaca import NAME, next_page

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


class NameChanges:
    """Alpaca ticker changes announced from *start* to *end*."""

    def __init__(self, start: date, end: date):
        self.start, self.end = start, end

    def plan(self, gaps: pl.DataFrame) -> list[Request]:
        del gaps
        return [replace(name_changes_request(self.start, self.end), cells=(("write", ""),))]

    def following(self, request: Request, body: bytes, earlier: list[bytes]) -> Request | None:
        return next_page(request, body)

    def parse(self, request: Request, body: bytes) -> pl.DataFrame:
        rows = parse_name_changes(body)
        return pl.DataFrame(rows) if rows else pl.DataFrame()


def parse_name_changes(body: bytes) -> list[dict]:
    """The name changes of one page: ``old_symbol``, ``new_symbol``, ``process_date``."""
    return list((json.loads(body).get("corporate_actions") or {}).get("name_changes") or [])
