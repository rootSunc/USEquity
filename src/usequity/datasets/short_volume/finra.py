"""FINRA's Reg SHO daily files: ``Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market``.

One file per day and facility (``FNSQ`` Nasdaq Carteret, ``FNQC`` Nasdaq
Chicago, ``FNYX`` NYSE, ``FNRA`` the ADF), and from 2018-08-01 ``CNMS``, their
sum. A facility without trades may return 403 or a file with a zero trailer.
The lake writes a class slash as a dot. Preserve suffix case because
``TpC`` and ``TPC`` are different securities.
"""

from __future__ import annotations

from datetime import date

import polars as pl
from equitylake_core.source import FetchError, Request

from usequity.sources.finra import NAME

URL = "https://cdn.finra.org/equity/regsho/daily/{file}shvol{day:%Y%m%d}.txt"
#: The first day of the consolidated file.
CONSOLIDATED_FROM = date(2018, 8, 1)
FACILITIES = ("FNSQ", "FNQC", "FNYX", "FNRA")
#: Facilities that reported every day; a day without their files is not answered.
REQUIRED = ("FNSQ", "FNYX")
_HEADER = b"Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market"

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
                symbol.strip().replace("/", "."),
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
        period, facility = request.cells[0]
        # FNYX on 2016-08-17 reports zero trades explicitly. This answers
        # only that facility. An empty HTTP body is never an answer.
        if facility in FACILITIES and body.splitlines() == [_HEADER, b"0"]:
            return pl.DataFrame(schema={**SCHEMA, "file": pl.String})
        try:
            rows = parse_short_volume(body)
        except ValueError as exc:
            raise FetchError(request, "invalid trade date") from exc
        # The trailer counts data lines. A partial response can still have
        # many valid rows and must not complete the entire session.
        trailer = body.rstrip().rsplit(b"\n", 1)[-1].strip()
        if (
            rows.is_empty()
            or not trailer.isdigit()
            or int(trailer) != rows.height
            or set(rows["trade_date"]) != {date.fromisoformat(period)}
            or rows["symbol"].n_unique() != rows.height
            or "" in rows["symbol"]
        ):
            raise FetchError(request, "incomplete or inconsistent short volume file")
        return rows.with_columns(file=pl.lit(facility))
