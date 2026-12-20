"""Forms 3, 4 and 5 two ways: SEC's quarterly data sets, and the filing's own XML.

A quarter's data set is one zip of tab-separated tables for every ownership
filing SEC took that quarter (2006 on): ``SUBMISSION`` for the filing,
``REPORTINGOWNER`` for who filed it, and four tables of lines (transactions
and holdings, non-derivative and derivative). The zip is about 10 MB and is
deleted once read. A filing made since the last published quarter is read
from its ``ownershipDocument`` XML. A line's key is its place among the lines
of its table: in the XML the order the filing lists them, in a data set the
order of SEC's surrogate keys, which is nearly always the same. The data sets
round prices and amounts to two decimals; the XML has them as filed.
"""

from __future__ import annotations

import re
import tempfile
from pathlib import Path
from xml.etree import ElementTree

import duckdb
import polars as pl
from equitylake_core.source import FetchError, Request

from usequity.datasets import sec_tables
from usequity.sources import sec

LISTING_URL = "https://www.sec.gov/data-research/sec-markets-data/insider-transactions-data-sets"
SITE = "https://www.sec.gov"
#: The forms whose XML is an ``ownershipDocument``.
FORMS = ("3", "3/A", "4", "4/A", "5", "5/A")

TRANSACTIONS = {
    "cik": pl.String,
    "accession": pl.String,
    "derivative": pl.Boolean,
    "entry": pl.String,
    "line": pl.Int32,
    "form": pl.String,
    "filed": pl.Date,
    "period": pl.Date,
    "security_title": pl.String,
    "transaction_date": pl.Date,
    "deemed_execution_date": pl.Date,
    "form_type": pl.String,
    "code": pl.String,
    "equity_swap": pl.Boolean,
    "timeliness": pl.String,
    "shares": pl.Float64,
    "price": pl.Float64,
    "value": pl.Float64,
    "acquired_disposed": pl.String,
    "shares_after": pl.Float64,
    "value_after": pl.Float64,
    "ownership": pl.String,
    "ownership_nature": pl.String,
    "conversion_price": pl.Float64,
    "exercise_date": pl.Date,
    "expiration_date": pl.Date,
    "underlying_title": pl.String,
    "underlying_shares": pl.Float64,
    "underlying_value": pl.Float64,
    "aff10b5one": pl.Boolean,
    "package": pl.String,
    "source": pl.String,
}
OWNERS = {
    "cik": pl.String,
    "accession": pl.String,
    "owner_cik": pl.String,
    "owner_name": pl.String,
    "director": pl.Boolean,
    "officer": pl.Boolean,
    "ten_percent_owner": pl.Boolean,
    "other": pl.Boolean,
    "officer_title": pl.String,
    "other_text": pl.String,
    "form": pl.String,
    "filed": pl.Date,
    "package": pl.String,
    "source": pl.String,
}
FOOTNOTES = {
    "cik": pl.String,
    "accession": pl.String,
    "footnote_id": pl.String,
    "text": pl.String,
    "form": pl.String,
    "filed": pl.Date,
    "package": pl.String,
    "source": pl.String,
}

_ZIP = re.compile(r'href="([^"]*/(\d{4}q[1-4])_form345\.zip)"')

# -- the quarterly data sets -----------------------------------------------------


def quarters(body: bytes) -> dict[str, str]:
    """Each quarter the listing page links (``2026q3``) and its zip's URL, oldest first."""
    found = {name: url for url, name in _ZIP.findall(body.decode("utf-8", "replace"))}
    return {
        name: (url if url.startswith("http") else SITE + url) for name, url in sorted(found.items())
    }


def listing_request() -> Request:
    """The page that links every quarter; small, and archived like any answer."""
    return Request(sec.NAME, "form345/listing", LISTING_URL)


class Listing:
    """The quarters SEC lists, as a source the fetcher's gather can run."""

    def plan(self, gaps: pl.DataFrame) -> list[Request]:
        del gaps
        return [listing_request()]

    def parse(self, request: Request, body: bytes) -> pl.DataFrame:
        del request
        found = quarters(body)
        return pl.DataFrame(
            {"quarter": list(found), "url": list(found.values())},
            schema={"quarter": pl.String, "url": pl.String},
        )


#: Our column, and the data set column it is read from in each of the four line tables
#: (non-derivative transactions, derivative transactions, and the two holdings tables).
_LINES = {
    "security_title": ("SECURITY_TITLE",) * 4,
    "transaction_date": ("TRANS_DATE", "TRANS_DATE", None, None),
    "deemed_execution_date": ("DEEMED_EXECUTION_DATE", "DEEMED_EXECUTION_DATE", None, None),
    "form_type": ("TRANS_FORM_TYPE",) * 4,
    "code": ("TRANS_CODE", "TRANS_CODE", None, None),
    "equity_swap": ("EQUITY_SWAP_INVOLVED", "EQUITY_SWAP_INVOLVED", None, None),
    "timeliness": ("TRANS_TIMELINESS", "TRANS_TIMELINESS", None, None),
    "shares": ("TRANS_SHARES", "TRANS_SHARES", None, None),
    "price": ("TRANS_PRICEPERSHARE", "TRANS_PRICEPERSHARE", None, None),
    "value": (None, "TRANS_TOTAL_VALUE", None, None),
    "acquired_disposed": ("TRANS_ACQUIRED_DISP_CD", "TRANS_ACQUIRED_DISP_CD", None, None),
    "shares_after": ("SHRS_OWND_FOLWNG_TRANS",) * 4,
    "value_after": ("VALU_OWND_FOLWNG_TRANS",) * 4,
    "ownership": ("DIRECT_INDIRECT_OWNERSHIP",) * 4,
    "ownership_nature": ("NATURE_OF_OWNERSHIP",) * 4,
    "conversion_price": (None, "CONV_EXERCISE_PRICE", None, "CONV_EXERCISE_PRICE"),
    # SEC spells it EXCERCISE in the transactions table.
    "exercise_date": (None, "EXCERCISE_DATE", None, "EXERCISE_DATE"),
    "expiration_date": (None, "EXPIRATION_DATE", None, "EXPIRATION_DATE"),
    "underlying_title": (None, "UNDLYNG_SEC_TITLE", None, "UNDLYNG_SEC_TITLE"),
    "underlying_shares": (None, "UNDLYNG_SEC_SHARES", None, "UNDLYNG_SEC_SHARES"),
    "underlying_value": (None, "UNDLYNG_SEC_VALUE", None, "UNDLYNG_SEC_VALUE"),
}
_TABLES = (
    ("NONDERIV_TRANS", "NONDERIV_TRANS_SK", False, "transaction"),
    ("DERIV_TRANS", "DERIV_TRANS_SK", True, "transaction"),
    ("NONDERIV_HOLDING", "NONDERIV_HOLDING_SK", False, "holding"),
    ("DERIV_HOLDING", "DERIV_HOLDING_SK", True, "holding"),
)
_MEMBERS = ("SUBMISSION.tsv", "REPORTINGOWNER.tsv") + tuple(f"{t[0]}.tsv" for t in _TABLES)


def extract(path: Path, quarter: str) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    """The lines, the reporting owners and the footnotes of one quarter's zip."""
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        folder = Path(temp)
        sec_tables.unpack(path, _MEMBERS, folder)
        try:
            sec_tables.unpack(path, ("FOOTNOTES.tsv",), folder)
        except ValueError:
            pass
        return _read(folder, quarter)


def _read(folder: Path, quarter: str) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    def table(name: str) -> str:
        return f"read_csv('{folder / name}.tsv', {sec_tables.OPTIONS})"

    con = duckdb.connect()
    try:
        submitted = con.sql(f"SELECT * FROM {table('SUBMISSION')} LIMIT 0").columns
        # The 10b5-1 box came in 2023; earlier quarters have no column for it.
        plan = sec_tables.value("AFF10B5ONE", pl.Boolean) if "AFF10B5ONE" in submitted else "NULL"
        con.sql(
            f"""
            CREATE TEMP TABLE sub AS
            SELECT ACCESSION_NUMBER AS accession, lpad(trim(ISSUERCIK), 10, '0') AS cik,
                   trim(DOCUMENT_TYPE) AS form,
                   {sec_tables.value("FILING_DATE", pl.Date)} AS filed,
                   {sec_tables.value("PERIOD_OF_REPORT", pl.Date)} AS period,
                   {plan} AS aff10b5one
            FROM {table("SUBMISSION")}
            QUALIFY row_number() OVER (PARTITION BY ACCESSION_NUMBER) = 1
            """
        )
        parts = []
        for index, (name, surrogate, derivative, entry) in enumerate(_TABLES):
            values = ", ".join(
                f"{sec_tables.value(sources[index], TRANSACTIONS[column])} AS {column}"
                for column, sources in _LINES.items()
            )
            parts.append(
                f"""
                SELECT ACCESSION_NUMBER AS accession, {str(derivative).lower()} AS derivative,
                       '{entry}' AS entry,
                       row_number() OVER (
                           PARTITION BY ACCESSION_NUMBER ORDER BY TRY_CAST({surrogate} AS BIGINT)
                       )::INTEGER AS line,
                       {values}
                FROM {table(name)}
                """
            )
        lines = con.sql(
            f"""
            SELECT s.cik, l.accession, l.derivative, l.entry, l.line, s.form, s.filed, s.period,
                   l.* EXCLUDE (accession, derivative, entry, line), s.aff10b5one
            FROM ({" UNION ALL ".join(parts)}) l JOIN sub s USING (accession)
            """
        ).pl()
        relation = "coalesce(RPTOWNER_RELATIONSHIP, '')"
        owners = con.sql(
            f"""
            SELECT s.cik, o.ACCESSION_NUMBER AS accession,
                   lpad(trim(o.RPTOWNERCIK), 10, '0') AS owner_cik,
                   nullif(trim(o.RPTOWNERNAME), '') AS owner_name,
                   contains({relation}, 'Director') AS director,
                   contains({relation}, 'Officer') AS officer,
                   contains({relation}, 'TenPercentOwner') AS ten_percent_owner,
                   contains({relation}, 'Other') AS other,
                   nullif(trim(o.RPTOWNER_TITLE), '') AS officer_title,
                   nullif(trim(o.RPTOWNER_TXT), '') AS other_text,
                   s.form, s.filed
            FROM {table("REPORTINGOWNER")} o JOIN sub s ON s.accession = o.ACCESSION_NUMBER
            WHERE nullif(trim(o.RPTOWNERCIK), '') IS NOT NULL
            QUALIFY row_number() OVER (PARTITION BY o.ACCESSION_NUMBER, owner_cik) = 1
            """
        ).pl()
        notes_file = folder / "FOOTNOTES.tsv"
        if notes_file.is_file():
            footnotes = con.sql(
                f"""
                SELECT s.cik, f.ACCESSION_NUMBER AS accession,
                       nullif(trim(f.FOOTNOTE_ID), '') AS footnote_id,
                       nullif(trim(f.FOOTNOTE_TXT), '') AS text,
                       s.form, s.filed
                FROM {table("FOOTNOTES")} f
                JOIN sub s ON s.accession = f.ACCESSION_NUMBER
                WHERE nullif(trim(f.FOOTNOTE_ID), '') IS NOT NULL
                QUALIFY row_number() OVER (
                    PARTITION BY f.ACCESSION_NUMBER, footnote_id
                ) = 1
                """
            ).pl()
        else:
            footnotes = pl.DataFrame(
                schema={
                    name: kind
                    for name, kind in FOOTNOTES.items()
                    if name not in ("package", "source")
                }
            )
    finally:
        con.close()
    stamp = (pl.lit(quarter).alias("package"), pl.lit(sec.NAME).alias("source"))
    return (
        lines.with_columns(*stamp).cast(TRANSACTIONS).select(list(TRANSACTIONS)),
        owners.with_columns(*stamp).cast(OWNERS).select(list(OWNERS)),
        footnotes.with_columns(*stamp).cast(FOOTNOTES).select(list(FOOTNOTES)),
    )


# -- one filing's XML ----------------------------------------------------------


def document_url(cik: str, accession: str, primary_document: str) -> str:
    """The raw XML of a filing: the primary document without the viewer's ``xslF345X06/``."""
    name = primary_document.rsplit("/", 1)[-1]
    return f"{sec.ARCHIVES}/data/{int(cik)}/{accession.replace('-', '')}/{name}"


def _text(node: ElementTree.Element | None, path: str) -> str | None:
    """The text at *path* under *node*, or its ``value`` child; None when blank."""
    if node is None:
        return None
    found = node.find(path)
    if found is None:
        return None
    value = found.find("value")
    text = (value if value is not None else found).text
    text = text.strip() if text else ""
    return text or None


def _flag(text: str | None) -> bool | None:
    if text is None:
        return None
    return {"1": True, "true": True, "0": False, "false": False}.get(text.lower())


def _number(text: str | None) -> float | None:
    try:
        return None if text is None else float(text.replace(",", ""))
    except ValueError:
        return None


def _day(text: str | None) -> str | None:
    # Dates may carry an offset (2026-09-28-05:00); the day is the first ten characters.
    return None if text is None else text[:10]


def parse_ownership(
    body: bytes, accession: str, filed: str
) -> tuple[list[dict], list[dict], list[dict]]:
    """The lines, the reporting owners and the footnotes of one ``ownershipDocument``.

    *accession* and *filed* come from the filing index: the document holds neither.
    """
    root = ElementTree.fromstring(body.strip())
    if root.tag != "ownershipDocument":
        raise ValueError(f"not an ownership document: <{root.tag}>")
    cik = _text(root, "issuer/issuerCik")
    if cik is None:
        raise ValueError("an ownership document without an issuer")
    cik = cik.zfill(10)
    form = _text(root, "documentType")
    head = {"cik": cik, "accession": accession, "form": form, "filed": filed}
    period = _day(_text(root, "periodOfReport"))
    plan = _flag(_text(root, "aff10b5One"))
    lines = []
    for table, derivative in (("nonDerivativeTable", False), ("derivativeTable", True)):
        prefix = "derivative" if derivative else "nonDerivative"
        for entry, tag in (("transaction", "Transaction"), ("holding", "Holding")):
            for number, node in enumerate(root.findall(f"{table}/{prefix}{tag}"), start=1):
                lines.append(
                    {
                        **head,
                        "derivative": derivative,
                        "entry": entry,
                        "line": number,
                        "period": period,
                        "security_title": _text(node, "securityTitle"),
                        "transaction_date": _day(_text(node, "transactionDate")),
                        "deemed_execution_date": _day(_text(node, "deemedExecutionDate")),
                        "form_type": _text(node, "transactionCoding/transactionFormType"),
                        "code": _text(node, "transactionCoding/transactionCode"),
                        "equity_swap": _flag(_text(node, "transactionCoding/equitySwapInvolved")),
                        "timeliness": _text(node, "transactionTimeliness"),
                        "shares": _number(_text(node, "transactionAmounts/transactionShares")),
                        "price": _number(
                            _text(node, "transactionAmounts/transactionPricePerShare")
                        ),
                        "value": _number(_text(node, "transactionAmounts/transactionTotalValue")),
                        "acquired_disposed": _text(
                            node, "transactionAmounts/transactionAcquiredDisposedCode"
                        ),
                        "shares_after": _number(
                            _text(node, "postTransactionAmounts/sharesOwnedFollowingTransaction")
                        ),
                        "value_after": _number(
                            _text(node, "postTransactionAmounts/valueOwnedFollowingTransaction")
                        ),
                        "ownership": _text(node, "ownershipNature/directOrIndirectOwnership"),
                        "ownership_nature": _text(node, "ownershipNature/natureOfOwnership"),
                        "conversion_price": _number(_text(node, "conversionOrExercisePrice")),
                        "exercise_date": _day(_text(node, "exerciseDate")),
                        "expiration_date": _day(_text(node, "expirationDate")),
                        "underlying_title": _text(
                            node, "underlyingSecurity/underlyingSecurityTitle"
                        ),
                        "underlying_shares": _number(
                            _text(node, "underlyingSecurity/underlyingSecurityShares")
                        ),
                        "underlying_value": _number(
                            _text(node, "underlyingSecurity/underlyingSecurityValue")
                        ),
                        "aff10b5one": plan,
                    }
                )
    owners = []
    for node in root.findall("reportingOwner"):
        owner = _text(node, "reportingOwnerId/rptOwnerCik")
        if owner is None:
            continue
        relation = node.find("reportingOwnerRelationship")
        owners.append(
            {
                **head,
                "owner_cik": owner.zfill(10),
                "owner_name": _text(node, "reportingOwnerId/rptOwnerName"),
                "director": bool(_flag(_text(relation, "isDirector"))),
                "officer": bool(_flag(_text(relation, "isOfficer"))),
                "ten_percent_owner": bool(_flag(_text(relation, "isTenPercentOwner"))),
                "other": bool(_flag(_text(relation, "isOther"))),
                "officer_title": _text(relation, "officerTitle"),
                "other_text": _text(relation, "otherText"),
            }
        )
    footnotes = []
    for node in root.findall("footnotes/footnote"):
        footnote_id = (node.get("id") or "").strip()
        text = "".join(node.itertext()).strip()
        if not footnote_id:
            continue
        footnotes.append({**head, "footnote_id": footnote_id, "text": text or None})
    return lines, owners, footnotes


def frames(
    lines: list[dict], owners: list[dict], footnotes: list[dict] | None = None
) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    """Rows from :func:`parse_ownership` as the three tables' frames, read from the filing."""

    def frame(rows: list[dict], schema: dict) -> pl.DataFrame:
        stamped = [{**row, "package": None, "source": sec.NAME} for row in rows]
        text = {name: pl.String if kind == pl.Date else kind for name, kind in schema.items()}
        out = (
            pl.DataFrame(stamped, schema=text, orient="row")
            if stamped
            else pl.DataFrame(schema=text)
        )
        dates = [name for name, kind in schema.items() if kind == pl.Date]
        return out.with_columns(pl.col(dates).str.to_date(strict=False)).select(list(schema))

    return frame(lines, TRANSACTIONS), frame(owners, OWNERS), frame(footnotes or [], FOOTNOTES)


class Documents:
    """The ``ownershipDocument`` of each filing in *filings* (cik, accession, filed, document).

    ``parse`` gives the lines, the owners and the footnotes together, told apart by ``part``.
    A document SEC answers but this cannot read fails its request.
    """

    def __init__(self, filings: pl.DataFrame):
        self.filings = filings

    def plan(self, gaps: pl.DataFrame) -> list[Request]:
        del gaps
        return [
            Request(
                sec.NAME,
                f"ownership/{row['accession']}|{row['filed']}",
                document_url(row["cik"], row["accession"], row["primary_document"]),
                cells=((str(row["filed"])[:4], row["accession"]),),
            )
            for row in self.filings.iter_rows(named=True)
        ]

    def parse(self, request: Request, body: bytes) -> pl.DataFrame:
        accession, filed = request.key.removeprefix("ownership/").split("|")
        try:
            lines, owners, footnotes = frames(*parse_ownership(body, accession, filed))
        except (ElementTree.ParseError, ValueError) as exc:
            raise FetchError(request, f"unreadable ownership document ({exc})") from exc
        return pl.concat(
            [
                lines.with_columns(part=pl.lit("line")),
                owners.with_columns(part=pl.lit("owner")),
                footnotes.with_columns(part=pl.lit("footnote")),
            ],
            how="diagonal_relaxed",
        )
