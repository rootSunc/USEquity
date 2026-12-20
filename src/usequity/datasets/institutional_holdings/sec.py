"""SEC's Form 13F data sets: every 13F filing of a period, and its information table.

A package is one zip of tab-separated tables: a calendar quarter of filings
until 2023 (``2023q4``), then three months of them (``01dec2023-29feb2024``),
which the windows of the 13F deadlines fall in. Packages may overlap at their
edges; a filing in two is the same rows twice. ``SUBMISSION``, ``COVERPAGE``
and ``SUMMARYPAGE`` give the report; ``INFOTABLE`` its holdings, numbered in
the order of SEC's surrogate keys. A zip is 40–110 MB and is deleted once read.
"""

from __future__ import annotations

import re
import tempfile
from datetime import date, datetime
from pathlib import Path

import duckdb
import polars as pl
from equitylake_core.source import Request

from usequity.datasets import sec_tables
from usequity.sources import sec

LISTING_URL = "https://www.sec.gov/data-research/sec-markets-data/form-13f-data-sets"
SITE = "https://www.sec.gov"
#: From this filing date on, the form asks for values in dollars; before it, in thousands.
DOLLARS_FROM = date(2023, 1, 3)
#: Filings of a security a quarter needs for their median value per share to be a reference.
PEERS = 3

HOLDINGS = {
    "cik": pl.String,
    "accession": pl.String,
    "line": pl.Int32,
    "form": pl.String,
    "period": pl.Date,
    "filed": pl.Date,
    "issuer_name": pl.String,
    "title_of_class": pl.String,
    "cusip": pl.String,
    "figi": pl.String,
    "value": pl.Float64,
    "shares": pl.Float64,
    "amount_type": pl.String,
    "put_call": pl.String,
    "discretion": pl.String,
    "other_managers": pl.String,
    "voting_sole": pl.Float64,
    "voting_shared": pl.Float64,
    "voting_none": pl.Float64,
    "package": pl.String,
    "source": pl.String,
}
REPORTS = {
    "cik": pl.String,
    "accession": pl.String,
    "form": pl.String,
    "period": pl.Date,
    "filed": pl.Date,
    "manager_name": pl.String,
    "report_type": pl.String,
    "amendment_number": pl.Int32,
    "amendment_type": pl.String,
    "file_number": pl.String,
    "other_managers_count": pl.Int32,
    "entry_total": pl.Int64,
    "value_total": pl.Float64,
    "confidential_omitted": pl.Boolean,
    "value_unit": pl.String,
    "value_unit_basis": pl.String,
    "package": pl.String,
    "source": pl.String,
}
_MEMBERS = ("SUBMISSION.tsv", "COVERPAGE.tsv", "SUMMARYPAGE.tsv", "INFOTABLE.tsv")
_ZIP = re.compile(r'href="([^"]*/([0-9a-z-]+)_form13f\.zip)"')


def start(name: str) -> date:
    """The first filing day a package covers: ``2023q4`` -> 2023-10-01, a window its first day."""
    if "q" in name and "-" not in name:
        year, quarter = name.split("q")
        return date(int(year), 3 * int(quarter) - 2, 1)
    return datetime.strptime(name.split("-")[0], "%d%b%Y").date()


def packages(body: bytes) -> dict[str, str]:
    """Each package the listing page links and its zip's URL, oldest first."""
    found = {name: url for url, name in _ZIP.findall(body.decode("utf-8", "replace"))}
    return {
        name: (url if url.startswith("http") else SITE + url)
        for name, url in sorted(found.items(), key=lambda item: start(item[0]))
    }


def listing_request() -> Request:
    """The page that links every package; small, and archived like any answer."""
    return Request(sec.NAME, "form13f/listing", LISTING_URL)


class Listing:
    """The packages SEC lists, as a source the fetcher's gather can run."""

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


def extract(path: Path, package: str) -> tuple[pl.DataFrame, pl.DataFrame]:
    """The holdings and the reports of one package zip."""
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        sec_tables.unpack(path, _MEMBERS, Path(temp))
        return _read(Path(temp), package)


def _read(folder: Path, package: str) -> tuple[pl.DataFrame, pl.DataFrame]:
    def table(name: str) -> str:
        return f"read_csv('{folder / name}.tsv', {sec_tables.OPTIONS})"

    v = sec_tables.value
    scale = "CASE u.value_unit WHEN 'thousands' THEN 1000 ELSE 1 END"
    con = duckdb.connect()
    try:
        con.sql(
            f"""
            CREATE TEMP TABLE sub AS
            SELECT ACCESSION_NUMBER AS accession, lpad(trim(CIK), 10, '0') AS cik,
                   trim(SUBMISSIONTYPE) AS form,
                   {v("FILING_DATE", pl.Date)} AS filed,
                   {v("PERIODOFREPORT", pl.Date)} AS period
            FROM {table("SUBMISSION")}
            QUALIFY row_number() OVER (PARTITION BY ACCESSION_NUMBER) = 1
            """
        )
        # A filing's unit: the form's for its filing date, unless its values per
        # share sit a thousandfold off what the other managers holding the same
        # security that quarter reported, taking each at the form's unit.
        con.sql(
            f"""
            CREATE TEMP TABLE unit AS
            WITH priced AS (
                SELECT s.accession, s.period, upper(trim(i.CUSIP)) AS cusip,
                       {v("i.VALUE", pl.Float64)}
                           * CASE WHEN s.filed < DATE '{DOLLARS_FROM}' THEN 1000 ELSE 1 END
                           / {v("i.SSHPRNAMT", pl.Float64)} AS per_share
                FROM {table("INFOTABLE")} i JOIN sub s ON s.accession = i.ACCESSION_NUMBER
                WHERE upper(trim(i.SSHPRNAMTTYPE)) = 'SH' AND nullif(trim(i.PUTCALL), '') IS NULL
                  AND TRY_CAST(i.SSHPRNAMT AS DOUBLE) > 0 AND TRY_CAST(i.VALUE AS DOUBLE) > 0
            ),
            peers AS (
                SELECT period, cusip, median(per_share) AS per_share
                FROM priced GROUP BY ALL HAVING count(DISTINCT accession) >= {PEERS}
            ),
            shifted AS (
                SELECT p.accession, median(log10(p.per_share / q.per_share)) AS shift
                FROM priced p JOIN peers q USING (period, cusip)
                GROUP BY 1
            ),
            decided AS (
                SELECT s.accession,
                       CASE WHEN s.filed < DATE '{DOLLARS_FROM}' THEN 'thousands' ELSE 'dollars'
                       END AS by_form,
                       d.shift
                FROM sub s LEFT JOIN shifted d USING (accession)
            )
            SELECT accession,
                   CASE WHEN by_form = 'thousands' AND shift > 1.5 THEN 'dollars'
                        WHEN by_form = 'dollars' AND shift < -1.5 THEN 'thousands'
                        ELSE by_form END AS value_unit,
                   CASE WHEN (by_form = 'thousands' AND shift > 1.5)
                          OR (by_form = 'dollars' AND shift < -1.5) THEN 'peers'
                        ELSE 'form' END AS value_unit_basis
            FROM decided
            """
        )
        holdings = con.sql(
            f"""
            SELECT s.cik, i.ACCESSION_NUMBER AS accession,
                   row_number() OVER (
                       PARTITION BY i.ACCESSION_NUMBER ORDER BY TRY_CAST(i.INFOTABLE_SK AS BIGINT)
                   )::INTEGER AS line,
                   s.form, s.period, s.filed,
                   {v("i.NAMEOFISSUER", pl.String)} AS issuer_name,
                   {v("i.TITLEOFCLASS", pl.String)} AS title_of_class,
                   upper({v("i.CUSIP", pl.String)}) AS cusip,
                   {v("i.FIGI", pl.String)} AS figi,
                   {v("i.VALUE", pl.Float64)} * {scale} AS value,
                   {v("i.SSHPRNAMT", pl.Float64)} AS shares,
                   upper({v("i.SSHPRNAMTTYPE", pl.String)}) AS amount_type,
                   upper({v("i.PUTCALL", pl.String)}) AS put_call,
                   upper({v("i.INVESTMENTDISCRETION", pl.String)}) AS discretion,
                   {v("i.OTHERMANAGER", pl.String)} AS other_managers,
                   {v("i.VOTING_AUTH_SOLE", pl.Float64)} AS voting_sole,
                   {v("i.VOTING_AUTH_SHARED", pl.Float64)} AS voting_shared,
                   {v("i.VOTING_AUTH_NONE", pl.Float64)} AS voting_none
            FROM {table("INFOTABLE")} i JOIN sub s ON s.accession = i.ACCESSION_NUMBER
            JOIN unit u ON u.accession = s.accession
            """
        ).pl()
        reports = con.sql(
            f"""
            SELECT s.cik, s.accession, s.form, s.period, s.filed,
                   {v("c.FILINGMANAGER_NAME", pl.String)} AS manager_name,
                   CASE upper(trim(c.REPORTTYPE))
                       WHEN '13F HOLDINGS REPORT' THEN 'holdings'
                       WHEN '13F NOTICE' THEN 'notice'
                       WHEN '13F COMBINATION REPORT' THEN 'combination' END AS report_type,
                   {v("c.AMENDMENTNO", pl.Int32)} AS amendment_number,
                   CASE upper(trim(c.AMENDMENTTYPE))
                       WHEN 'RESTATEMENT' THEN 'restatement'
                       WHEN 'NEW HOLDINGS' THEN 'new_holdings' END AS amendment_type,
                   {v("c.FORM13FFILENUMBER", pl.String)} AS file_number,
                   {v("p.OTHERINCLUDEDMANAGERSCOUNT", pl.Int32)} AS other_managers_count,
                   {v("p.TABLEENTRYTOTAL", pl.Int64)} AS entry_total,
                   {v("p.TABLEVALUETOTAL", pl.Float64)} * {scale} AS value_total,
                   {v("p.ISCONFIDENTIALOMITTED", pl.Boolean)} AS confidential_omitted,
                   u.value_unit, u.value_unit_basis
            FROM sub s JOIN unit u ON u.accession = s.accession
            LEFT JOIN (
                SELECT * FROM {table("COVERPAGE")}
                QUALIFY row_number() OVER (PARTITION BY ACCESSION_NUMBER) = 1
            ) c ON c.ACCESSION_NUMBER = s.accession
            LEFT JOIN (
                SELECT * FROM {table("SUMMARYPAGE")}
                QUALIFY row_number() OVER (PARTITION BY ACCESSION_NUMBER) = 1
            ) p ON p.ACCESSION_NUMBER = s.accession
            """
        ).pl()
    finally:
        con.close()
    stamp = (pl.lit(package).alias("package"), pl.lit(sec.NAME).alias("source"))
    return (
        holdings.with_columns(*stamp).cast(HOLDINGS).select(list(HOLDINGS)),
        reports.with_columns(*stamp).cast(REPORTS).select(list(REPORTS)),
    )
