"""SEC EDGAR: who files, what they filed and when, and the XBRL facts in their statements.

Public information that may be copied and passed on; SEC asks to be cited as
the source. It takes no key, but every request must carry a User-Agent naming
the application and a contact address, and no client may send more than ten
requests a second.

Three kinds of answer are used:

* ``submissions``: one issuer's header (name, SIC, fiscal year end, ...) and
  its filings, each with the moment EDGAR accepted it. The JSON lists the
  latest thousand or so filings; older ones are in further files it names.
* ``companyfacts``: every XBRL fact an issuer reported without dimensions,
  once per filing that reported it, so a restated number appears again
  under the later filing.
* the daily form index: one line per filing and filer disseminated that day,
  which says whose submissions and facts changed.

Both kinds of per-issuer JSON also come as one nightly bulk file of every
issuer (about 1.4 and 1.6 GB), which a first fill reads instead of asking
ten thousand times.
"""

from __future__ import annotations

import json
import shutil
import urllib.request
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import polars as pl
from equitylake_core.source import Policy, Request

from usequity.sources import Info

NAME = "sec"
INFO = Info(
    name=NAME,
    title="SEC EDGAR",
    url="https://www.sec.gov/search-filings/edgar-application-programming-interfaces",
    official=True,
    redistributable=True,
    # Not a secret: SEC wants an application name and a contact address.
    credentials={"user_agent": "SEC_USER_AGENT"},
    # At most ten requests a second, from all of a client's machines together.
    min_interval=0.12,
    limits="10 requests a second; a User-Agent with a contact address",
    headers=lambda values: {"User-Agent": values["user_agent"]},
    # An answer takes about a third of a second, so one at a time reaches three
    # a second; eight in flight let the pace, not the round trip, set the rate.
    concurrency=8,
)

DATA = "https://data.sec.gov"
ARCHIVES = "https://www.sec.gov/Archives/edgar"
TICKERS_URL = "https://www.sec.gov/files/company_tickers_exchange.json"
BULK_FACTS_URL = f"{ARCHIVES}/daily-index/xbrl/companyfacts.zip"
BULK_SUBMISSIONS_URL = f"{ARCHIVES}/daily-index/bulkdata/submissions.zip"


def cik10(cik: int | str) -> str:
    """The ten-digit, zero-padded form SEC files and the lake keys use."""
    return f"{int(cik):010d}"


def tickers_request() -> Request:
    """Every company with a listed ticker today, with its CIK and exchange."""
    return Request(NAME, "company_tickers_exchange", TICKERS_URL)


def parse_tickers(body: bytes) -> list[tuple[str, str, str | None]]:
    """``(cik, ticker, exchange)`` for every row of the ticker list."""
    document = json.loads(body)
    fields = document["fields"]
    at = {name: fields.index(name) for name in ("cik", "ticker", "exchange")}
    return [
        (cik10(row[at["cik"]]), str(row[at["ticker"]]), row[at["exchange"]])
        for row in document["data"]
    ]


def submissions_request(cik: str) -> Request:
    # Ten thousand issuers' current view, reproducible from EDGAR: not archived.
    return Request(NAME, f"submissions/{cik}", f"{DATA}/submissions/CIK{cik}.json", archive=False)


def submissions_page_request(name: str) -> Request:
    """A further file of older filings that a submissions answer names."""
    return Request(NAME, f"submissions/{name}", f"{DATA}/submissions/{name}", archive=False)


def companyfacts_request(cik: str) -> Request:
    return Request(
        NAME, f"companyfacts/{cik}", f"{DATA}/api/xbrl/companyfacts/CIK{cik}.json", archive=False
    )


def daily_index_request(day: date) -> Request:
    quarter = (day.month - 1) // 3 + 1
    return Request(
        NAME,
        f"form-index/{day:%Y%m%d}",
        f"{ARCHIVES}/daily-index/{day.year}/QTR{quarter}/form.{day:%Y%m%d}.idx",
    )


#: The columns of an issuer row, from the header of a submissions answer.
ISSUER_FIELDS = {
    "name": "name",
    "entity_type": "entityType",
    "sic": "sic",
    "sic_description": "sicDescription",
    "category": "category",
    "fiscal_year_end": "fiscalYearEnd",
    "state_of_incorporation": "stateOfIncorporation",
    "ein": "ein",
}


def parse_issuer(document: dict) -> dict:
    """The issuer row of a parsed submissions answer."""
    row = {"cik": cik10(document["cik"])}
    for column, field in ISSUER_FIELDS.items():
        value = document.get(field)
        row[column] = str(value) if value not in (None, "") else None
    row["tickers"] = [str(t) for t in document.get("tickers") or []]
    row["exchanges"] = [str(e) for e in document.get("exchanges") or [] if e]
    return row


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
FACT_SCHEMA = {
    "cik": pl.String,
    "accession": pl.String,
    "taxonomy": pl.String,
    "concept": pl.String,
    "unit": pl.String,
    "period_start": pl.Date,
    "period_end": pl.Date,
    "days": pl.Int32,
    "value": pl.Float64,
    "fiscal_year": pl.Int32,
    "fiscal_period": pl.String,
    "form": pl.String,
    "filed": pl.Date,
    "frame": pl.String,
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


def parse_submissions(body: bytes) -> tuple[dict, pl.DataFrame, list[str]]:
    """The issuer, its latest filings, and the names of the files holding older ones."""
    document = json.loads(body)
    issuer = parse_issuer(document)
    filings = document.get("filings") or {}
    older = [entry["name"] for entry in filings.get("files") or []]
    return issuer, parse_filings(issuer["cik"], filings.get("recent") or {}), older


def parse_companyfacts(body: bytes) -> pl.DataFrame:
    """One row per fact per filing that reported it.

    ``fy``, ``fp`` and ``form`` describe the filing, not the fact's period: a
    10-K's prior-year comparatives carry the 10-K's ``fy``. ``frame`` is set
    on the one fact SEC picked for a calendar period across all filings.
    """
    document = json.loads(body)
    if not document.get("cik"):
        return pl.DataFrame(schema=FACT_SCHEMA)
    cik = cik10(document["cik"])
    columns: dict[str, list] = {
        name: []
        for name in (
            "taxonomy",
            "concept",
            "unit",
            "start",
            "end",
            "val",
            "accn",
            "fy",
            "fp",
            "form",
            "filed",
            "frame",
        )
    }
    for taxonomy, concepts in (document.get("facts") or {}).items():
        for concept, described in concepts.items():
            for unit, facts in (described.get("units") or {}).items():
                for fact in facts:
                    columns["taxonomy"].append(taxonomy)
                    columns["concept"].append(concept)
                    columns["unit"].append(unit)
                    for name in (
                        "start",
                        "end",
                        "val",
                        "accn",
                        "fy",
                        "fp",
                        "form",
                        "filed",
                        "frame",
                    ):
                        columns[name].append(fact.get(name))
    frame = pl.DataFrame(
        {
            **{
                name: pl.Series(columns[name], dtype=pl.String)
                for name in columns
                if name not in ("val", "fy")
            },
            "val": pl.Series(columns["val"], dtype=pl.Float64, strict=False),
            "fy": pl.Series(columns["fy"], dtype=pl.Int32, strict=False),
        }
    )
    start, end = pl.col("start").str.to_date(), pl.col("end").str.to_date()
    return frame.select(
        pl.lit(cik).alias("cik"),
        pl.col("accn").alias("accession"),
        "taxonomy",
        "concept",
        "unit",
        start.alias("period_start"),
        end.alias("period_end"),
        pl.when(start.is_null())
        .then(0)
        .otherwise((end - start).dt.total_days() + 1)
        .cast(pl.Int32)
        .alias("days"),
        pl.col("val").alias("value"),
        pl.col("fy").alias("fiscal_year"),
        pl.col("fp").alias("fiscal_period"),
        "form",
        pl.col("filed").str.to_date(),
        "frame",
    ).cast(FACT_SCHEMA)


def parse_daily_index(body: bytes) -> list[tuple[str, str, str]]:
    """``(form, cik, accession)`` for every line of a daily form index."""
    lines = body.decode("latin-1").splitlines()
    try:
        start = next(i for i, line in enumerate(lines) if line.startswith("-----")) + 1
    except StopIteration:
        return []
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


def download(policy: Policy, url: str, target: Path) -> int:
    """Stream *url* to *target* under *policy*'s headers; returns the bytes written.

    Bulk files are a gigabyte and more, so they are not read into memory and
    not kept in the raw archive.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(target.suffix + ".part")
    request = urllib.request.Request(url, headers=dict(policy.headers))
    with urllib.request.urlopen(request, timeout=600) as reply, open(partial, "wb") as out:
        shutil.copyfileobj(reply, out, length=1 << 20)
    partial.replace(target)
    return target.stat().st_size


def bulk_members(path: Path, ciks: set[str], *, pages: bool = False) -> Iterator[tuple[str, bytes]]:
    """``(cik, body)`` for every file of a bulk zip that belongs to one of *ciks*.

    With *pages*, the further files of older filings are included too.
    """
    import zipfile

    with zipfile.ZipFile(path) as archive:
        for info in archive.infolist():
            name = info.filename
            if not name.startswith("CIK") or not name.endswith(".json"):
                continue
            cik = name[3:13]
            if cik not in ciks or (not pages and "-submissions-" in name):
                continue
            yield cik, archive.read(info)
