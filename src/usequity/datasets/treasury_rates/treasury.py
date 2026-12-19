"""The Treasury's yearly CSV of daily par yields, and turning it into rows.

A year's file has one line per business day and one column per tenor
offered that year (``1 Mo``, ``1.5 Month``, ``30 Yr``); a tenor not offered
on a day is blank. Each filled cell is a row.
"""

from __future__ import annotations

import csv
import io
import re
from datetime import datetime

import polars as pl
from equitylake_core.source import Request

from usequity.sources.treasury import NAME

URL = (
    "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
    "daily-treasury-rates.csv/{year}/all"
)
#: The first year the Treasury publishes the par curve for.
FIRST_YEAR = 1990

SCHEMA = {
    "rate_date": pl.Date,
    "tenor": pl.String,
    "months": pl.Float64,
    "rate": pl.Float64,
}

_HEADER = re.compile(r"^\s*([\d.]+)\s*(Mo|Month|Yr|Year)s?\s*$", re.IGNORECASE)


def year_request(year: int) -> Request:
    return Request(
        NAME,
        f"yield-curve/{year}",
        URL.format(year=year),
        (
            ("type", "daily_treasury_yield_curve"),
            ("field_tdr_date_value", str(year)),
            ("page", ""),
            ("_format", "csv"),
        ),
    )


def tenor(header: str) -> tuple[str, float] | None:
    """``("1.5M", 1.5)`` for ``1.5 Month``, ``("30Y", 360.0)`` for ``30 Yr``; None otherwise."""
    found = _HEADER.match(header)
    if found is None:
        return None
    count, unit = found.group(1), found.group(2).lower()
    number = float(count)
    shown = count.rstrip("0").rstrip(".") if "." in count else count
    if unit.startswith("y"):
        return f"{shown}Y", number * 12
    return f"{shown}M", number


def parse_curve(body: bytes) -> pl.DataFrame:
    """One row per day and tenor of a year's CSV (``SCHEMA``)."""
    reader = csv.reader(io.StringIO(body.decode("utf-8-sig")))
    header = next(reader, None)
    if not header or header[0].strip().lower() != "date":
        raise ValueError(f"not a Treasury yield curve file: {header!r}")
    tenors = [tenor(column) for column in header[1:]]
    unknown = [column for column, known in zip(header[1:], tenors, strict=True) if known is None]
    if unknown:
        raise ValueError(f"unknown tenor column(s) {unknown}")
    rows = []
    for line in reader:
        if not line or not line[0].strip():
            continue
        day = datetime.strptime(line[0].strip(), "%m/%d/%Y").date()
        for (name, months), cell in zip(tenors, line[1:], strict=False):
            cell = cell.strip()
            if cell and cell.upper() != "N/A":
                rows.append((day, name, months, float(cell)))
    return pl.DataFrame(rows, schema=SCHEMA, orient="row")


class YieldCurve:
    """The curve of every year from *first* to *last*: one request a year, no pages."""

    def __init__(self, first: int, last: int):
        self.first, self.last = first, last

    def plan(self, gaps: pl.DataFrame) -> list[Request]:
        return [year_request(year) for year in range(self.first, self.last + 1)]

    def following(self, request: Request, body: bytes, earlier: list[bytes]) -> Request | None:
        return None

    def parse(self, request: Request, body: bytes) -> pl.DataFrame:
        return parse_curve(body)
