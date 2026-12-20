"""SEC's fails-to-deliver files: one pipe-separated text file per half month.

A file is a zip of ``SETTLEMENT DATE|CUSIP|SYMBOL|QUANTITY (FAILS)|DESCRIPTION|PRICE``
lines and two trailer lines. Until 2009 a file covered a month (``200907``);
since then the first half (``201403a``, days 1–15) and the second (``201403b``).
A few are posted under a ``_0`` suffix. Each is 1–2 MB.
"""

from __future__ import annotations

import calendar
import re
import zipfile
from datetime import date
from pathlib import Path

import polars as pl
from equitylake_core.source import Request

from usequity.sources import sec

LISTING_URL = "https://www.sec.gov/data-research/sec-markets-data/fails-deliver-data"
SITE = "https://www.sec.gov"

SCHEMA = {
    "settlement_date": pl.Date,
    "cusip": pl.String,
    "symbol": pl.String,
    "quantity": pl.Int64,
    "price": pl.Float64,
    "description": pl.String,
    "published": pl.Date,
    "package": pl.String,
    "source": pl.String,
}
_ZIP = re.compile(r'href="([^"]*cnsfails(\d{6}[ab]?)(?:_\d)?\.zip)"')


def ends(package: str) -> date:
    """The last settlement day a file can hold: the 15th for an ``a`` file, else the month's end."""
    year, month = int(package[:4]), int(package[4:6])
    if package.endswith("a"):
        return date(year, month, 15)
    return date(year, month, calendar.monthrange(year, month)[1])


def published(package: str) -> date:
    """A day by which the file was surely posted: a month after the period it covers ends."""
    end = ends(package)
    year, month = (end.year + 1, 1) if end.month == 12 else (end.year, end.month + 1)
    return date(year, month, min(end.day, calendar.monthrange(year, month)[1]))


def packages(body: bytes) -> dict[str, str]:
    """Each file the listing page links and its zip's URL, oldest first."""
    found = {name: url for url, name in _ZIP.findall(body.decode("utf-8", "replace"))}
    return {
        name: (url if url.startswith("http") else SITE + url)
        for name, url in sorted(found.items(), key=lambda item: ends(item[0]))
    }


def listing_request() -> Request:
    """The page that links every file; small, and archived like any answer."""
    return Request(sec.NAME, "fails/listing", LISTING_URL)


class Listing:
    """The files SEC lists, as a source the fetcher's gather can run."""

    def plan(self, gaps: pl.DataFrame) -> list[Request]:
        del gaps
        return [listing_request()]

    def parse(self, request: Request, body: bytes) -> pl.DataFrame:
        del request
        found = packages(body)
        return pl.DataFrame(
            {"package": list(found), "url": list(found.values())},
            schema={"package": pl.String, "url": pl.String},
        )


def parse_fails(text: bytes, package: str) -> pl.DataFrame:
    """The rows of one file's text (:data:`SCHEMA`); trailer and malformed lines are skipped."""
    rows = []
    for line in text.decode("latin-1").splitlines():
        cells = line.split("|")
        if len(cells) != 6 or not cells[0].strip().isdigit():
            continue
        day, cusip, symbol, quantity, description, price = (cell.strip() for cell in cells)
        if len(day) != 8 or len(cusip) != 9:
            continue
        rows.append(
            (
                date(int(day[:4]), int(day[4:6]), int(day[6:])),
                cusip.upper(),
                symbol.upper() or None,
                int(quantity) if quantity.isdigit() else None,
                _number(price),
                description or None,
            )
        )
    frame = pl.DataFrame(rows, schema=list(SCHEMA)[:6], orient="row")
    return (
        frame.with_columns(
            pl.lit(published(package)).alias("published"),
            pl.lit(package).alias("package"),
            pl.lit(sec.NAME).alias("source"),
        )
        .cast(SCHEMA)
        # A file lists a day and CUSIP once; should one repeat, the last line stands.
        .unique(["settlement_date", "cusip"], keep="last", maintain_order=True)
    )


def _number(text: str) -> float | None:
    try:
        return float(text)
    except ValueError:
        return None


def extract(path: Path, package: str) -> pl.DataFrame:
    """The rows of one downloaded zip: its one file, ``.txt`` or (2022-05b) unnamed."""
    with zipfile.ZipFile(path) as archive:
        files = [info for info in archive.infolist() if not info.is_dir()]
        if len(files) != 1:
            raise ValueError(f"{path.name} holds {len(files)} files, not one")
        return parse_fails(archive.read(files[0]), package)
