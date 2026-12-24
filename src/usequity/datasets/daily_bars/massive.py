"""Massive grouped daily bars: one request, every symbol that traded that session."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, datetime
from math import isfinite
from zoneinfo import ZoneInfo

import polars as pl
from equitylake_core.source import FetchError, Request

from usequity.sources.massive import NAME
from usequity.symbols import plain

_NEW_YORK = ZoneInfo("America/New_York")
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


class GroupedDaily:
    """Massive's grouped bars: one request per session named in the gaps.

    The answer is the whole session, so the cell's entity is empty. A row
    with no volume is not a bar; see :func:`parse_grouped`.
    """

    def plan(self, gaps: pl.DataFrame) -> list[Request]:
        days = sorted({date.fromisoformat(period) for period in gaps["period"].to_list()})
        return [replace(grouped_request(day), cells=((day.isoformat(), ""),)) for day in days]

    def parse(self, request: Request, body: bytes) -> pl.DataFrame:
        """The session's bars. ``request`` names the day; the symbols are in the body."""
        day = date.fromisoformat(request.key.split("/")[-1])
        try:
            data = json.loads(body)
            rows = data.get("results")
            if (
                data.get("status", "OK") not in {"OK", "DELAYED"}
                or data.get("adjusted", False) is not False
                or data.get("next_url")
                or not isinstance(rows, list)
                or data.get("resultsCount", len(rows)) != len(rows)
                or not rows
            ):
                raise ValueError
            symbols = set()
            for row in rows:
                volume = row["v"]
                if not isfinite(volume) or volume < 0:
                    raise ValueError
                if not volume:
                    continue
                symbol = row["T"]
                if not isinstance(symbol, str) or not symbol or symbol in symbols:
                    raise ValueError
                if "t" in row and datetime.fromtimestamp(row["t"] / 1000, _NEW_YORK).date() != day:
                    raise ValueError
                symbols.add(symbol)
            if not any(map(plain, symbols)):
                raise ValueError
            return _prices(rows)
        except (
            ValueError,
            TypeError,
            AttributeError,
            KeyError,
            OverflowError,
            OSError,
            pl.exceptions.PolarsError,
        ) as exc:
            raise FetchError(request, "incomplete or invalid grouped session") from exc


def parse_grouped(body: bytes) -> pl.DataFrame:
    """Symbol and prices of each bar in a grouped response, in the vendor's own spelling.

    A row with no volume is left out: it carries no trade count and is no bar.
    Measured over 19 sessions (2026-11-05 to 12-01), such rows were exchange
    test issues and a fund's placeholder price on the day before its first
    trade (IVEA, 2026-11-24), which no tape source has a bar for.
    """
    return _prices(json.loads(body).get("results") or [])


def _prices(results: list[dict]) -> pl.DataFrame:
    rows = [
        (item["T"], item.get("o"), item.get("h"), item.get("l"), item.get("c"))
        for item in results
        if item.get("v")
    ]
    return pl.DataFrame(rows, schema=GROUPED_SCHEMA, orient="row")
