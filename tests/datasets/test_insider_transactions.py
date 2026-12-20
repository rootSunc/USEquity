"""insider_transactions and insider_owners: SEC's quarterly data sets, a filing's XML, and refresh."""

from __future__ import annotations

import zipfile
from datetime import UTC, date, datetime
from pathlib import Path

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError
from equitylake_core.source import Fetcher, Policy, Response

from usequity import REGISTRY, USLake
from usequity.datasets.insider_transactions import sec as form345
from usequity.health import Report
from usequity.steps import insider

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "sec" / "form4.xml"
ACCESSION = "0000905148-26-004310"
CIK = "0001031203"


def _tsv(rows: list[list[str]]) -> str:
    return "\n".join("\t".join(row) for row in rows) + "\n"


# The fixture's filing as SEC's data set gives it, surrogate keys out of order.
SUBMISSION = [
    "ACCESSION_NUMBER FILING_DATE PERIOD_OF_REPORT DATE_OF_ORIG_SUB NO_SECURITIES_OWNED "
    "NOT_SUBJECT_SEC16 FORM3_HOLDINGS_REPORTED FORM4_TRANS_REPORTED DOCUMENT_TYPE ISSUERCIK "
    "ISSUERNAME ISSUERTRADINGSYMBOL REMARKS AFF10B5ONE".split(),
    [
        ACCESSION,
        "30-SEP-2026",
        "28-SEP-2026",
        "",
        "",
        "0",
        "",
        "",
        "4",
        CIK,
        "Example Inc.",
        "EX",
        "",
        "1",
    ],
]
OWNER = [
    "ACCESSION_NUMBER RPTOWNERCIK RPTOWNERNAME RPTOWNER_RELATIONSHIP RPTOWNER_TITLE "
    "RPTOWNER_TXT RPTOWNER_STREET1 RPTOWNER_STREET2 RPTOWNER_CITY RPTOWNER_STATE "
    "RPTOWNER_ZIPCODE RPTOWNER_STATE_DESC FILE_NUMBER".split(),
    [
        ACCESSION,
        "0001604405",
        "Doe Jane",
        "Director,Officer",
        "Chief Executive Officer",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
    ],
    [
        ACCESSION,
        "0002147119",
        "Doe Family Trust",
        "TenPercentOwner",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
    ],
]
_NONDERIV = (
    "ACCESSION_NUMBER NONDERIV_TRANS_SK SECURITY_TITLE SECURITY_TITLE_FN TRANS_DATE TRANS_DATE_FN "
    "DEEMED_EXECUTION_DATE DEEMED_EXECUTION_DATE_FN TRANS_FORM_TYPE TRANS_CODE EQUITY_SWAP_INVOLVED "
    "EQUITY_SWAP_TRANS_CD_FN TRANS_TIMELINESS TRANS_TIMELINESS_FN TRANS_SHARES TRANS_SHARES_FN "
    "TRANS_PRICEPERSHARE TRANS_PRICEPERSHARE_FN TRANS_ACQUIRED_DISP_CD TRANS_ACQUIRED_DISP_CD_FN "
    "SHRS_OWND_FOLWNG_TRANS SHRS_OWND_FOLWNG_TRANS_FN VALU_OWND_FOLWNG_TRANS VALU_OWND_FOLWNG_TRANS_FN "
    "DIRECT_INDIRECT_OWNERSHIP DIRECT_INDIRECT_OWNERSHIP_FN NATURE_OF_OWNERSHIP NATURE_OF_OWNERSHIP_FN"
).split()


def _row(header: list[str], **values: str) -> list[str]:
    return [values.get(column, "") for column in header]


NONDERIV = [
    _NONDERIV,
    _row(
        _NONDERIV,
        ACCESSION_NUMBER=ACCESSION,
        NONDERIV_TRANS_SK="9078408",
        SECURITY_TITLE="Common Stock",
        TRANS_DATE="29-SEP-2026",
        TRANS_FORM_TYPE="4",
        TRANS_CODE="S",
        EQUITY_SWAP_INVOLVED="0",
        TRANS_SHARES="1672.0",
        TRANS_PRICEPERSHARE="240.83",
        TRANS_ACQUIRED_DISP_CD="D",
        SHRS_OWND_FOLWNG_TRANS="110888.0",
        DIRECT_INDIRECT_OWNERSHIP="D",
    ),
    _row(
        _NONDERIV,
        ACCESSION_NUMBER=ACCESSION,
        NONDERIV_TRANS_SK="9078407",
        SECURITY_TITLE="Common Stock",
        TRANS_DATE="28-SEP-2026",
        TRANS_FORM_TYPE="4",
        TRANS_CODE="P",
        EQUITY_SWAP_INVOLVED="0",
        TRANS_SHARES="12560.0",
        TRANS_PRICEPERSHARE="239.5",
        TRANS_PRICEPERSHARE_FN="F1",
        TRANS_ACQUIRED_DISP_CD="A",
        SHRS_OWND_FOLWNG_TRANS="112560.0",
        DIRECT_INDIRECT_OWNERSHIP="I",
        NATURE_OF_OWNERSHIP="By trust",
    ),
]
_NONDERIV_HOLDING = (
    "ACCESSION_NUMBER NONDERIV_HOLDING_SK SECURITY_TITLE SECURITY_TITLE_FN TRANS_FORM_TYPE "
    "TRANS_FORM_TYPE_FN SHRS_OWND_FOLWNG_TRANS SHRS_OWND_FOLWNG_TRANS_FN VALU_OWND_FOLWNG_TRANS "
    "VALU_OWND_FOLWNG_TRANS_FN DIRECT_INDIRECT_OWNERSHIP DIRECT_INDIRECT_OWNERSHIP_FN "
    "NATURE_OF_OWNERSHIP NATURE_OF_OWNERSHIP_FN"
).split()
NONDERIV_HOLDING = [
    _NONDERIV_HOLDING,
    _row(
        _NONDERIV_HOLDING,
        ACCESSION_NUMBER=ACCESSION,
        NONDERIV_HOLDING_SK="5",
        SECURITY_TITLE="Common Stock",
        SHRS_OWND_FOLWNG_TRANS="5000.0",
        DIRECT_INDIRECT_OWNERSHIP="I",
        NATURE_OF_OWNERSHIP="By spouse",
    ),
]
_DERIV = (
    "ACCESSION_NUMBER DERIV_TRANS_SK SECURITY_TITLE SECURITY_TITLE_FN CONV_EXERCISE_PRICE "
    "CONV_EXERCISE_PRICE_FN TRANS_DATE TRANS_DATE_FN DEEMED_EXECUTION_DATE DEEMED_EXECUTION_DATE_FN "
    "TRANS_FORM_TYPE TRANS_CODE EQUITY_SWAP_INVOLVED EQUITY_SWAP_TRANS_CD_FN TRANS_TIMELINESS "
    "TRANS_TIMELINESS_FN TRANS_SHARES TRANS_SHARES_FN TRANS_TOTAL_VALUE TRANS_TOTAL_VALUE_FN "
    "TRANS_PRICEPERSHARE TRANS_PRICEPERSHARE_FN TRANS_ACQUIRED_DISP_CD TRANS_ACQUIRED_DISP_CD_FN "
    "EXCERCISE_DATE EXCERCISE_DATE_FN EXPIRATION_DATE EXPIRATION_DATE_FN UNDLYNG_SEC_TITLE "
    "UNDLYNG_SEC_TITLE_FN UNDLYNG_SEC_SHARES UNDLYNG_SEC_SHARES_FN UNDLYNG_SEC_VALUE "
    "UNDLYNG_SEC_VALUE_FN SHRS_OWND_FOLWNG_TRANS SHRS_OWND_FOLWNG_TRANS_FN VALU_OWND_FOLWNG_TRANS "
    "VALU_OWND_FOLWNG_TRANS_FN DIRECT_INDIRECT_OWNERSHIP DIRECT_INDIRECT_OWNERSHIP_FN "
    "NATURE_OF_OWNERSHIP NATURE_OF_OWNERSHIP_FN"
).split()
DERIV = [
    _DERIV,
    _row(
        _DERIV,
        ACCESSION_NUMBER=ACCESSION,
        DERIV_TRANS_SK="77",
        SECURITY_TITLE="Stock Option (right to buy)",
        CONV_EXERCISE_PRICE="100.0",
        TRANS_DATE="28-SEP-2026",
        TRANS_FORM_TYPE="4",
        TRANS_CODE="M",
        EQUITY_SWAP_INVOLVED="0",
        TRANS_SHARES="2000.0",
        TRANS_PRICEPERSHARE="0.0",
        TRANS_ACQUIRED_DISP_CD="D",
        EXCERCISE_DATE_FN="F2",
        EXPIRATION_DATE="01-FEB-2030",
        UNDLYNG_SEC_TITLE="Common Stock",
        UNDLYNG_SEC_SHARES="2000.0",
        SHRS_OWND_FOLWNG_TRANS="8000.0",
        DIRECT_INDIRECT_OWNERSHIP="D",
    ),
]
_DERIV_HOLDING = (
    "ACCESSION_NUMBER DERIV_HOLDING_SK SECURITY_TITLE SECURITY_TITLE_FN CONV_EXERCISE_PRICE "
    "CONV_EXERCISE_PRICE_FN TRANS_FORM_TYPE TRANS_FORM_TYPE_FN EXERCISE_DATE EXERCISE_DATE_FN "
    "EXPIRATION_DATE EXPIRATION_DATE_FN UNDLYNG_SEC_TITLE UNDLYNG_SEC_TITLE_FN UNDLYNG_SEC_SHARES "
    "UNDLYNG_SEC_SHARES_FN UNDLYNG_SEC_VALUE UNDLYNG_SEC_VALUE_FN SHRS_OWND_FOLWNG_TRANS "
    "SHRS_OWND_FOLWNG_TRANS_FN VALU_OWND_FOLWNG_TRANS VALU_OWND_FOLWNG_TRANS_FN "
    "DIRECT_INDIRECT_OWNERSHIP DIRECT_INDIRECT_OWNERSHIP_FN NATURE_OF_OWNERSHIP NATURE_OF_OWNERSHIP_FN"
).split()


FOOTNOTES = [
    ["ACCESSION_NUMBER", "FOOTNOTE_ID", "FOOTNOTE_TXT"],
    [ACCESSION, "F1", "Weighted average price."],
    [ACCESSION, "F2", "Vests in four equal yearly parts."],
]


def _zip(path: Path, *, submission=SUBMISSION, accession=ACCESSION, filed="30-SEP-2026") -> Path:
    swap = {ACCESSION: accession, "30-SEP-2026": filed}
    tables = {
        "SUBMISSION": submission,
        "REPORTINGOWNER": OWNER,
        "NONDERIV_TRANS": NONDERIV,
        "NONDERIV_HOLDING": NONDERIV_HOLDING,
        "DERIV_TRANS": DERIV,
        "DERIV_HOLDING": [_DERIV_HOLDING],
        "FOOTNOTES": FOOTNOTES,
    }
    with zipfile.ZipFile(path, "w") as archive:
        for name, rows in tables.items():
            rows = [[swap.get(cell, cell) for cell in row] for row in rows]
            archive.writestr(f"{name}.tsv", _tsv(rows))
    return path


def test_a_quarter_and_the_filing_itself_give_the_same_rows(tmp_path):
    bulk_lines, bulk_owners, bulk_notes = form345.extract(_zip(tmp_path / "q.zip"), "2026q3")
    xml_lines, xml_owners, xml_notes = form345.frames(
        *form345.parse_ownership(FIXTURE.read_bytes(), ACCESSION, "2026-09-30")
    )
    order = ["derivative", "entry", "line"]
    drop = ["package"]
    assert bulk_lines.sort(order).drop(drop).equals(xml_lines.sort(order).drop(drop))
    assert bulk_owners.sort("owner_cik").drop(drop).equals(xml_owners.sort("owner_cik").drop(drop))
    assert (
        bulk_notes.sort("footnote_id").drop(drop).equals(xml_notes.sort("footnote_id").drop(drop))
    )
    assert xml_notes["text"].to_list() == [
        "Weighted average price.",
        "Vests in four equal yearly parts.",
    ]
    sale = xml_lines.filter(pl.col("code") == "S").row(0, named=True)
    # Lines are numbered in the filing's order, which the surrogate keys follow.
    assert sale["line"] == 2 and sale["transaction_date"] == date(2026, 9, 29)
    option = xml_lines.filter(pl.col("derivative")).row(0, named=True)
    assert option["exercise_date"] is None and option["expiration_date"] == date(2030, 2, 1)
    assert set(bulk_lines["package"]) == {"2026q3"} and set(xml_lines["package"]) == {None}
    assert xml_owners.filter(pl.col("owner_cik") == "0001604405")["officer"].item()


def test_a_quarter_before_the_10b5_1_box_reads_it_as_unknown(tmp_path):
    old = [SUBMISSION[0][:-1], SUBMISSION[1][:-1]]
    lines, _owners, _notes = form345.extract(_zip(tmp_path / "q.zip", submission=old), "2010q1")
    assert lines["aff10b5one"].null_count() == lines.height == 4


def test_the_listing_gives_every_quarter_by_its_full_url():
    page = (
        b'<a href="/files/structureddata/data/insider-transactions-data-sets/2026q1_form345.zip">'
        b'<a href="/files/datastandardsinnovation/data/insider-transactions-data-sets/2026q3_form345.zip">'
        b'<a href="https://www.sec.gov/files/structureddata/data/insider-transactions-data-sets/2006q1_form345.zip">'
    )
    found = form345.quarters(page)
    assert list(found) == ["2006q1", "2026q1", "2026q3"]
    assert found["2026q3"].startswith("https://www.sec.gov/files/datastandardsinnovation/")
    assert insider.after("2026q3") == date(2026, 10, 1)
    assert insider.after("2026q4") == date(2027, 1, 1)


@pytest.fixture
def lake(tmp_path):
    try:
        return USLake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))


def _filings(rows: list[tuple[str, str, date, datetime]]) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "cik": [CIK] * len(rows),
            "accession": [row[0] for row in rows],
            "form": [row[1] for row in rows],
            "filed": [row[2] for row in rows],
            "accepted_at": [row[3] for row in rows],
            "report_date": [None] * len(rows),
            "items": [None] * len(rows),
            "primary_document": ["xslF345X06/form4.xml"] * len(rows),
            "is_xbrl": [False] * len(rows),
            "is_inline_xbrl": [False] * len(rows),
            "size": [1] * len(rows),
            "source": ["sec"] * len(rows),
        },
        schema_overrides={
            "report_date": pl.Date,
            "items": pl.String,
            "accepted_at": pl.Datetime("us", "UTC"),
        },
    )


def test_refresh_reads_quarters_then_the_filings_since(lake, tmp_path):
    later = "0000905148-26-009999"
    with lake.write("filings") as write:
        write.put(
            "filings",
            _filings(
                [
                    (ACCESSION, "4", date(2026, 9, 30), datetime(2026, 9, 30, 21, tzinfo=UTC)),
                    (later, "4", date(2026, 10, 2), datetime(2026, 10, 2, 22, tzinfo=UTC)),
                    (
                        "0000000000-26-000001",
                        "8-K",
                        date(2026, 10, 2),
                        datetime(2026, 10, 2, tzinfo=UTC),
                    ),
                ]
            ),
        )
        write.commit()
    base = b'<a href="/files/datastandardsinnovation/data/insider-transactions-data-sets/'
    pages = {"page": base + b'2026q3_form345.zip">'}
    asked: list[str] = []

    def transport(url, headers, timeout):
        asked.append(url)
        if url == form345.LISTING_URL:
            return Response(200, pages["page"])
        return Response(200, FIXTURE.read_bytes())

    downloads: list[str] = []

    def download(policy, url, target):
        downloads.append(url)
        if "2026q4" in url:
            _zip(target, accession=later, filed="02-OCT-2026")
        else:
            _zip(target)
        return target.stat().st_size

    fetcher = Fetcher({"sec": Policy("sec")}, transport=transport, sleep=lambda _: None)
    report = Report()
    insider.refresh(lake, fetcher, report, download=download)
    assert not report.failures, report.failures
    assert len(downloads) == 1 and downloads[0].endswith("2026q3_form345.zip")
    assert asked == [
        form345.LISTING_URL,
        "https://www.sec.gov/Archives/edgar/data/1031203/000090514826009999/form4.xml",
    ]
    lines = lake.load("insider_transactions")
    assert lines.group_by("accession", "package").len().sort("accession").rows() == [
        (ACCESSION, "2026q3", 4),
        (later, None, 4),
    ]
    assert lake.load("insider_owners").height == 4
    notes = lake.load("insider_footnotes")
    assert set(notes["footnote_id"]) == {"F1", "F2"}
    assert notes.filter(pl.col("accession") == later)["package"].null_count() == 2
    # Known from the filing's acceptance: the Form 4 of 2026-10-02 is not known the day before.
    known = lake.load("insider_transactions", as_of="2026-10-01")
    assert set(known["accession"]) == {ACCESSION}

    asked.clear()
    downloads.clear()
    insider.refresh(lake, fetcher, Report(), download=download)
    assert asked == [form345.LISTING_URL] and not downloads

    # The quarter of a filing read from its XML arrives: the exact rows stay.
    pages["page"] += base + b'2026q4_form345.zip">'
    insider.refresh(lake, fetcher, Report(), download=download)
    assert downloads == [downloads[0]] and downloads[0].endswith("2026q4_form345.zip")
    kept = lake.load("insider_transactions").filter(pl.col("accession") == later)
    assert kept.height == 4 and kept["package"].null_count() == 4
