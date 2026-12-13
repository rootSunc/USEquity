"""SEC's Financial Statement and Notes data sets: the cover-page facts of each package.

A package is one zip of tab-separated tables for every XBRL filing SEC took in a
quarter (2009–2025Q3) or a month (from 2025-10). Only the cover facts are read:
``num`` for the share count, ``txt`` for the trading symbols and 12(b) titles,
``dim`` for the class each was tagged with and ``sub`` for the filing. The zip
is 100–400 MB and is deleted once read; what is kept is a few thousand rows.
"""

from __future__ import annotations

import re
import tempfile
import zipfile
from pathlib import Path

import duckdb
import polars as pl
from equitylake_core.source import Request

from usequity.sources import sec

LISTING_URL = (
    "https://www.sec.gov/data-research/sec-markets-data/financial-statement-notes-data-sets"
)
PACKAGE_URL = "https://www.sec.gov/files/dera/data/financial-statement-notes-data-sets/{}_notes.zip"
#: Counts filed in 2015 are the ones known at the start of 2016, where bars begin.
FLOOR = "2015q1"
SHARES = "EntityCommonStockSharesOutstanding"
TEXT_TAGS = ("TradingSymbol", "Security12bTitle")
MEMBERS = ("num.tsv", "txt.tsv", "dim.tsv", "sub.tsv")
SCHEMA = {
    "cik": pl.String,
    "accession": pl.String,
    "form": pl.String,
    "filed": pl.Date,
    "accepted_at": pl.Datetime("us", "UTC"),
    "share_class": pl.String,
    "as_of_date": pl.Date,
    "shares": pl.Float64,
    "symbols": pl.List(pl.String),
    "titles": pl.List(pl.String),
    "package": pl.String,
    "source": pl.String,
}
_NAME = re.compile(r"financial-statement-notes-data-sets/(\d{4}(?:q[1-4]|_\d{2}))_notes\.zip")


def listing_request() -> Request:
    """The page that links every package; small, and archived like any answer."""
    return Request(sec.NAME, "notes/listing", LISTING_URL)


class Listing:
    """The packages SEC lists, as a source the fetcher's gather can run."""

    def plan(self, gaps: pl.DataFrame) -> list[Request]:
        del gaps
        return [listing_request()]

    def parse(self, request: Request, body: bytes) -> pl.DataFrame:
        del request
        return pl.DataFrame({"package": packages(body)}, schema={"package": pl.String})


def packages(body: bytes) -> list[str]:
    """Package names on the listing page from :data:`FLOOR` on, oldest first.

    Quarters (``2025q3``) until SEC switched to months (``2025_10``); names do not
    sort in time order, so each is ordered by its first month.
    """
    found = set(_NAME.findall(body.decode("utf-8", "replace")))
    return sorted((name for name in found if start(name) >= start(FLOOR)), key=start)


def start(name: str) -> tuple[int, int]:
    """The year and first month a package covers."""
    if "q" in name:
        year, quarter = name.split("q")
        return int(year), 3 * int(quarter) - 2
    year, month = name.split("_")
    return int(year), int(month)


def extract(path: Path, package: str) -> pl.DataFrame:
    """The cover rows of one package zip: one per filing that states a share count and class."""
    with tempfile.TemporaryDirectory(dir=path.parent) as temp, zipfile.ZipFile(path) as archive:
        for member in MEMBERS:
            archive.extract(member, temp)
        return _read(Path(temp), package)


def _read(folder: Path, package: str) -> pl.DataFrame:
    options = (
        "delim='\t', header=true, quote='', escape='', all_varchar=true, "
        "strict_mode=false, null_padding=true"
    )

    def table(name: str) -> str:
        return f"read_csv('{folder / name}', {options})"

    con = duckdb.connect()
    try:
        frame = con.sql(
            f"""
            WITH dim AS (SELECT dimhash, rtrim(segments, ';') AS share_class FROM {table("dim.tsv")}),
            num AS (
                SELECT n.adsh, coalesce(d.share_class, '') AS share_class,
                       max(strptime(n.ddate, '%Y%m%d')::DATE) AS as_of_date,
                       arg_max(TRY_CAST(n.value AS DOUBLE), n.ddate) AS shares
                FROM {table("num.tsv")} n LEFT JOIN dim d ON n.dimh = d.dimhash
                WHERE n.tag = '{SHARES}' AND coalesce(n.coreg, '') = '' AND n.uom = 'shares'
                  AND n.value IS NOT NULL
                GROUP BY ALL
            ),
            txt AS (
                SELECT t.adsh, coalesce(d.share_class, '') AS share_class,
                       list(DISTINCT trim(t.value) ORDER BY trim(t.value))
                           FILTER (t.tag = 'TradingSymbol') AS symbols,
                       list(DISTINCT trim(t.value) ORDER BY trim(t.value))
                           FILTER (t.tag = 'Security12bTitle') AS titles
                FROM {table("txt.tsv")} t LEFT JOIN dim d ON t.dimh = d.dimhash
                WHERE t.tag IN {TEXT_TAGS} AND coalesce(t.coreg, '') = ''
                  AND nullif(trim(t.value), '') IS NOT NULL
                GROUP BY ALL
            ),
            counted AS (SELECT DISTINCT adsh FROM num),
            classes AS (
                SELECT adsh, share_class FROM num
                UNION
                SELECT adsh, share_class FROM txt WHERE adsh IN (SELECT adsh FROM counted)
            )
            SELECT lpad(s.cik, 10, '0') AS cik, c.adsh AS accession, s.form,
                   strptime(s.filed, '%Y%m%d')::DATE AS filed,
                   (TRY_CAST(s.accepted AS TIMESTAMP) AT TIME ZONE 'America/New_York')
                       AS accepted_at,
                   c.share_class, n.as_of_date, n.shares,
                   coalesce(t.symbols, []) AS symbols, coalesce(t.titles, []) AS titles
            FROM classes c
            JOIN {table("sub.tsv")} s ON s.adsh = c.adsh
            LEFT JOIN num n ON n.adsh = c.adsh AND n.share_class = c.share_class
            LEFT JOIN txt t ON t.adsh = c.adsh AND t.share_class = c.share_class
            """
        ).pl()
    finally:
        con.close()
    return (
        frame.with_columns(
            pl.lit(package).alias("package"),
            pl.lit(sec.NAME).alias("source"),
            pl.col("accepted_at").dt.convert_time_zone("UTC"),
        )
        .select(list(SCHEMA))
        .cast(SCHEMA)
        .sort("accession", "share_class")
    )
