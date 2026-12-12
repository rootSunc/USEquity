"""SEC submissions and the daily form index: what was filed, and when EDGAR accepted it."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date

import polars as pl
from equitylake_core.source import Request

from usequity.datasets.issuers.sec import ISSUER_FIELDS, parse_issuer
from usequity.sources.sec import ARCHIVES, DATA, NAME, cik10


def submissions_request(cik: str) -> Request:
    # Ten thousand issuers' current view, reproducible from EDGAR: not archived.
    return Request(NAME, f"submissions/{cik}", f"{DATA}/submissions/CIK{cik}.json", archive=False)


def submissions_page_request(name: str) -> Request:
    """A further file of older filings that a submissions answer names."""
    return Request(NAME, f"submissions/{name}", f"{DATA}/submissions/{name}", archive=False)


#: The first day EDGAR published its daily index as ``index.YYYYMMDD.json``.
#: From then on it stopped writing ``form.YYYYMMDD.idx`` (asking for it gets
#: HTTP 403), and no JSON index exists for an earlier day.
JSON_INDEX_FROM = date(2026, 12, 7)


def daily_index_request(day: date) -> Request:
    quarter = (day.month - 1) // 3 + 1
    name = f"index.{day:%Y%m%d}.json" if day >= JSON_INDEX_FROM else f"form.{day:%Y%m%d}.idx"
    return Request(
        NAME, f"form-index/{day:%Y%m%d}", f"{ARCHIVES}/daily-index/{day.year}/QTR{quarter}/{name}"
    )


FILING_SCHEMA = {
    "cik": pl.String,
    "accession": pl.String,
    "form": pl.String,
    "filed": pl.Date,
    "accepted_at": pl.Datetime("us", "UTC"),
    "report_date": pl.Date,
    "items": pl.String,
    "primary_document": pl.String,
    "is_xbrl": pl.Boolean,
    "is_inline_xbrl": pl.Boolean,
    "size": pl.Int64,
}

_FILING_FIELDS = {
    "accession": "accessionNumber",
    "form": "form",
    "filed": "filingDate",
    "accepted_at": "acceptanceDateTime",
    "report_date": "reportDate",
    "items": "items",
    "primary_document": "primaryDocument",
    "is_xbrl": "isXBRL",
    "is_inline_xbrl": "isInlineXBRL",
    "size": "size",
}


def parse_filings(cik: str, block: dict) -> pl.DataFrame:
    """The filing rows of a submissions ``recent`` block, or of a further file of older ones.

    ``acceptanceDateTime`` is UTC: a 10-K at 13:05:15Z shows as 08:05:15 on
    the filing's (Eastern) index page.
    """
    count = len(block.get("accessionNumber") or [])
    columns = {
        column: block.get(field) or [None] * count for column, field in _FILING_FIELDS.items()
    }
    frame = pl.DataFrame(
        {
            name: pl.Series(
                values,
                dtype=pl.Int64 if name in ("is_xbrl", "is_inline_xbrl", "size") else pl.String,
                strict=False,
            )
            for name, values in columns.items()
        }
    )
    empty = lambda column: pl.when(pl.col(column) == "").then(None).otherwise(pl.col(column))  # noqa: E731
    return frame.select(
        pl.lit(cik).alias("cik"),
        "accession",
        "form",
        pl.col("filed").str.to_date(),
        empty("accepted_at")
        .str.to_datetime("%Y-%m-%dT%H:%M:%S%.fZ", time_unit="us", time_zone="UTC")
        .alias("accepted_at"),
        empty("report_date").str.to_date().alias("report_date"),
        empty("items").alias("items"),
        empty("primary_document").alias("primary_document"),
        (pl.col("is_xbrl") == 1).alias("is_xbrl"),
        (pl.col("is_inline_xbrl") == 1).alias("is_inline_xbrl"),
        "size",
    ).cast(FILING_SCHEMA)


class DailyIndex:
    """One day's EDGAR daily index: the fixed-width form index, or JSON from ``JSON_INDEX_FROM``."""

    def __init__(self, day: date):
        self.day = day

    def plan(self, gaps: pl.DataFrame) -> list[Request]:
        del gaps
        return [daily_index_request(self.day)]

    def parse(self, request: Request, body: bytes) -> pl.DataFrame:
        json_index = request.url.endswith(".json")
        rows = parse_daily_index_json(body) if json_index else parse_daily_index(body)
        schema = {"form": pl.String, "cik": pl.String, "accession": pl.String}
        if not rows:
            return pl.DataFrame(schema=schema)
        return pl.DataFrame(rows, schema=schema, orient="row")


class Submissions:
    """The current submissions file of each CIK. Older files are named, not fetched."""

    def __init__(self, ciks: list[str]):
        self.ciks = list(ciks)

    def plan(self, gaps: pl.DataFrame) -> list[Request]:
        del gaps
        return [replace(submissions_request(cik), cells=(("write", cik),)) for cik in self.ciks]

    def parse(self, request: Request, body: bytes) -> pl.DataFrame:
        return submissions_frame(body)


class OlderFilings:
    """A further submissions file named by a current answer."""

    def __init__(self, names: list[str]):
        self.names = list(names)

    def plan(self, gaps: pl.DataFrame) -> list[Request]:
        del gaps
        return [submissions_page_request(name) for name in self.names]

    def parse(self, request: Request, body: bytes) -> pl.DataFrame:
        name = request.key.split("/", 1)[1]
        return parse_filings(name[3:13], json.loads(body))


def submissions_frame(body: bytes) -> pl.DataFrame:
    """Filings and one issuer row from a submissions answer.

    The issuer row carries ``older_files``, the further files this answer names.
    Those are fetched separately: this body is not archived, so nothing else
    can read them back out of it.
    """
    issuer, filings, older = parse_submissions(body)
    header = {
        "row_kind": ["issuer"],
        "cik": [issuer["cik"]],
        "older_files": [older],
        "tickers": [issuer["tickers"]],
        "exchanges": [issuer["exchanges"]],
        "former_names": [issuer["former_names"]],
    }
    for column in ISSUER_FIELDS:
        header[column] = [issuer[column]]
    issuer_row = pl.DataFrame(header)
    if filings.is_empty():
        return issuer_row
    return pl.concat(
        [filings.with_columns(pl.lit("filing").alias("row_kind")), issuer_row],
        how="diagonal_relaxed",
    )


def split_submissions(frame: pl.DataFrame) -> tuple[list[dict], pl.DataFrame, list[str]]:
    """Issuer rows, filing rows, and the names of older filing files."""
    empty = pl.DataFrame(schema=FILING_SCHEMA)
    if frame.is_empty() or "row_kind" not in frame.columns:
        return [], empty, []
    filings = frame.filter(pl.col("row_kind") == "filing")
    filed = empty if filings.is_empty() else filings.select(list(FILING_SCHEMA))
    issuers: list[dict] = []
    older: list[str] = []
    keys = ("cik", *ISSUER_FIELDS, "tickers", "exchanges", "former_names")
    for row in frame.filter(pl.col("row_kind") == "issuer").iter_rows(named=True):
        issuers.append({key: row.get(key) for key in keys})
        for name in row.get("older_files") or []:
            older.append(name)
        # A null list column arrives as None; an empty one as [].
        issuers[-1]["tickers"] = issuers[-1]["tickers"] or []
        issuers[-1]["exchanges"] = issuers[-1]["exchanges"] or []
        issuers[-1]["former_names"] = issuers[-1]["former_names"] or []
    return issuers, filed, older


def parse_submissions(body: bytes) -> tuple[dict, pl.DataFrame, list[str]]:
    """The issuer, its latest filings, and the names of the files holding older ones."""
    document = json.loads(body)
    issuer = parse_issuer(document)
    filings = document.get("filings") or {}
    older = [entry["name"] for entry in filings.get("files") or []]
    return issuer, parse_filings(issuer["cik"], filings.get("recent") or {}), older


def parse_daily_index(body: bytes) -> list[tuple[str, str, str]]:
    """``(form, cik, accession)`` for every line of a daily form index."""
    lines = body.decode("latin-1").splitlines()
    try:
        start = next(i for i, line in enumerate(lines) if line.startswith("-----")) + 1
    except StopIteration:
        raise ValueError("EDGAR daily index is missing its header separator") from None
    found = []
    for line in lines[start:]:
        parts = line.split()
        if len(parts) < 5 or not parts[-1].endswith(".txt"):
            continue
        # Form types have spaces in them ("SCHEDULE 13G/A"); the last four
        # fields are fixed: company name ends before the CIK.
        form = line[:17].strip()
        accession = parts[-1].rsplit("/", 1)[-1].removesuffix(".txt")
        found.append((form, cik10(parts[-3]), accession))
    return found


def parse_daily_index_json(body: bytes) -> list[tuple[str, str, str]]:
    """``(form, cik, accession)`` for every entry of a daily JSON index."""
    return [
        (
            entry["formType"],
            cik10(entry["cik"]),
            entry["fileName"].rsplit("/", 1)[-1].removesuffix(".txt"),
        )
        for entry in json.loads(body)
    ]
