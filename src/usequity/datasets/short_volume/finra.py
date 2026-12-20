"""FINRA's Reg SHO daily files: ``Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market``.

One file per day and facility (``FNSQ`` Nasdaq Carteret, ``FNQC`` Nasdaq
Chicago, ``FNYX`` NYSE, ``FNRA`` the ADF), and from 2018-08-01 ``CNMS``, their
sum. A facility that reported nothing that day has no file: the CDN answers
403. Tickers write a class with a slash (``BRK/B``); the lake writes a dot.
"""

from __future__ import annotations

from datetime import date

import polars as pl
from equitylake_core.source import Request

from usequity.sources.finra import NAME

URL = "https://cdn.finra.org/equity/regsho/daily/{file}shvol{day:%Y%m%d}.txt"
#: The first day of the consolidated file.
CONSOLIDATED_FROM = date(2018, 8, 1)
FACILITIES = ("FNSQ", "FNQC", "FNYX", "FNRA")
#: Facilities that reported every day; a day without their files is not answered.
REQUIRED = ("FNSQ", "FNYX")

SCHEMA = {
    "trade_date": pl.Date,
    "symbol": pl.String,
    "short_volume": pl.Float64,
    "short_exempt_volume": pl.Float64,
    "total_volume": pl.Float64,
    "markets": pl.String,
}


def files(day: date) -> tuple[str, ...]:
    """The files that make up *day*."""
    return ("CNMS",) if day >= CONSOLIDATED_FROM else FACILITIES


def day_request(day: date, file: str) -> Request:
    # Official files asked for once and never changed: not kept in the raw archive.
    return Request(
        NAME,
        f"regsho/{file}/{day:%Y%m%d}",
        URL.format(file=file, day=day),
        archive=False,
        cells=((day.isoformat(), file),),
    )


def parse_short_volume(body: bytes) -> pl.DataFrame:
    """The rows of one file (:data:`SCHEMA`); the header and the count line are skipped."""
    rows = []
    for line in body.decode("latin-1").splitlines():
        cells = line.split("|")
        if len(cells) != 6 or not cells[0].isdigit() or len(cells[0]) != 8:
            continue
        day, symbol, short, exempt, total, markets = cells
        try:
            numbers = float(short), float(exempt or 0), float(total)
        except ValueError:
            continue
        rows.append(
            (
                date(int(day[:4]), int(day[4:6]), int(day[6:])),
                symbol.strip().upper().replace("/", "."),
                *numbers,
                markets.strip() or None,
            )
        )
    return pl.DataFrame(rows, schema=SCHEMA, orient="row")


def combine(frames: list[pl.DataFrame]) -> pl.DataFrame:
    """One row per day and ticker from the facilities' rows: volumes summed, markets joined."""
    if not frames:
        return pl.DataFrame(schema=SCHEMA)
    return (
        pl.concat(frames)
        .group_by("trade_date", "symbol")
        .agg(
            pl.col("short_volume").sum(),
            pl.col("short_exempt_volume").sum(),
            pl.col("total_volume").sum(),
            pl.col("markets")
            .str.split(",")
            .list.explode(keep_nulls=False, empty_as_null=False)
            .unique()
            .sort()
            .str.join(","),
        )
        .select(list(SCHEMA))
    )


class Days:
    """The files of each day in *days*; ``parse`` keeps the file a row came from."""

    def __init__(self, days: list[date]):
        self.days = days

    def plan(self, gaps: pl.DataFrame) -> list[Request]:
        del gaps
        return [day_request(day, file) for day in self.days for file in files(day)]

    def parse(self, request: Request, body: bytes) -> pl.DataFrame:
        return parse_short_volume(body).with_columns(file=pl.lit(request.cells[0][1]))
