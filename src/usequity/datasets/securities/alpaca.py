"""Alpaca name changes: the old ticker, the new one, and the date it changed."""

from __future__ import annotations

import json
from datetime import date

from equitylake_core.source import Request

from usequity.sources.alpaca import NAME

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


def parse_name_changes(body: bytes) -> list[dict]:
    """The name changes of one page: ``old_symbol``, ``new_symbol``, ``process_date``."""
    return list((json.loads(body).get("corporate_actions") or {}).get("name_changes") or [])
