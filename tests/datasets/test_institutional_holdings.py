"""institutional_holdings and institutional_reports: SEC's Form 13F data sets, and refresh."""

from __future__ import annotations

import zipfile
from datetime import date
from pathlib import Path

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError
from equitylake_core.source import Fetcher, Policy, Response

from usequity import REGISTRY, USLake
from usequity.datasets.institutional_holdings import sec as form13f
from usequity.health import Report
from usequity.steps import holdings

MANAGER = "0001067983"


def _tsv(rows: list[list[str]]) -> str:
    return "\n".join("\t".join(row) for row in rows) + "\n"


def _zip(
    path: Path,
    accession: str,
    filed: str,
    period: str,
    folder: str = "",
    scale: int = 1,
    peers: tuple[tuple[str, int], ...] = (),
) -> Path:
    """A package of a report, and of *peers* holding the same, each ``(accession, scale)``.

    A *scale* of 1000 writes values in dollars at a $200 price; 1 writes thousands.
    """
    tables: dict[str, list[list[str]]] = {
        "SUBMISSION": ["ACCESSION_NUMBER FILING_DATE SUBMISSIONTYPE CIK PERIODOFREPORT".split()],
        "COVERPAGE": [
            (
                "ACCESSION_NUMBER REPORTCALENDARORQUARTER ISAMENDMENT AMENDMENTNO AMENDMENTTYPE "
                "FILINGMANAGER_NAME REPORTTYPE FORM13FFILENUMBER"
            ).split()
        ],
        "SUMMARYPAGE": [
            (
                "ACCESSION_NUMBER OTHERINCLUDEDMANAGERSCOUNT TABLEENTRYTOTAL TABLEVALUETOTAL "
                "ISCONFIDENTIALOMITTED"
            ).split()
        ],
        "INFOTABLE": [
            (
                "ACCESSION_NUMBER INFOTABLE_SK NAMEOFISSUER TITLEOFCLASS CUSIP FIGI VALUE "
                "SSHPRNAMT SSHPRNAMTTYPE PUTCALL INVESTMENTDISCRETION OTHERMANAGER "
                "VOTING_AUTH_SOLE VOTING_AUTH_SHARED VOTING_AUTH_NONE"
            ).split()
        ],
    }
    for number, (filing, times) in enumerate(((accession, scale), *peers)):
        cik = str(1067983 + number)
        tables["SUBMISSION"].append([filing, filed, "13F-HR", cik, period])
        tables["COVERPAGE"].append(
            [filing, period, "N", "", "", "Example Capital", "13F HOLDINGS REPORT", "028-1"]
        )
        tables["SUMMARYPAGE"].append([filing, "0", "3", str(400 * times), "N"])
        # Surrogate keys out of order: lines follow them, not the file.
        tables["INFOTABLE"] += [
            [
                filing,
                f"{number}2",
                "APPLE INC",
                "COM",
                "037833100",
                "",
                str(100 * times),
                "500",
                "SH",
                "",
                "SOLE",
                "",
                "500",
                "0",
                "0",
            ],
            [
                filing,
                f"{number}1",
                "EXAMPLE INC",
                "COM",
                "12345a105",
                "",
                str(200 * times),
                "1000",
                "SH",
                "Put",
                "DFND",
                "1,2",
                "0",
                "0",
                "1000",
            ],
            [
                filing,
                f"{number}3",
                "OTHER INC",
                "COM",
                "99999B109",
                "",
                str(100 * times),
                "500",
                "SH",
                "",
                "SOLE",
                "",
                "500",
                "0",
                "0",
            ],
        ]
    with zipfile.ZipFile(path, "w") as archive:
        for name, rows in tables.items():
            archive.writestr(f"{folder}{name}.tsv", _tsv(rows))
    return path


def test_a_package_before_2023_is_scaled_from_thousands(tmp_path):
    zipped = _zip(tmp_path / "q.zip", "0000950123-22-000001", "14-NOV-2022", "30-SEP-2022")
    found, reports = form13f.extract(zipped, "2022q4")
    ordered = found.sort("line")
    assert ordered["cusip"].to_list() == ["12345A105", "037833100", "99999B109"]
    assert ordered["value"].to_list() == [200_000.0, 100_000.0, 100_000.0]
    assert ordered["put_call"].to_list() == ["PUT", None, None]
    assert ordered["other_managers"].to_list() == ["1,2", None, None]
    assert found["period"].unique().to_list() == [date(2022, 9, 30)]
    row = reports.row(0, named=True)
    assert row["report_type"] == "holdings" and row["value_total"] == 400_000.0
    assert row["confidential_omitted"] is False and row["amendment_type"] is None


def test_a_package_from_2023_is_in_dollars_wherever_its_tables_sit(tmp_path):
    # Some packages keep their tables in a folder inside the zip.
    folder = "01SEP2026-30NOV2026_form13f/"
    zipped = _zip(
        tmp_path / "q.zip", "0000950123-26-000001", "14-NOV-2026", "30-SEP-2026", folder, 1000
    )
    found, reports = form13f.extract(zipped, "01sep2026-30nov2026")
    assert sorted(found["value"].to_list()) == [100_000.0, 100_000.0, 200_000.0]
    assert reports.select("value_total", "value_unit", "value_unit_basis").row(0) == (
        400_000.0,
        "dollars",
        "form",
    )


def test_a_filing_a_thousandfold_off_its_peers_is_read_in_the_other_unit(tmp_path):
    def units(zipped: Path, package: str) -> dict[str, tuple]:
        found, reports = form13f.extract(zipped, package)
        totals = found.group_by("accession").agg(pl.col("value").sum())
        joined = reports.join(totals, on="accession")
        return {
            row["accession"]: (row["value_unit"], row["value_unit_basis"], row["value"])
            for row in joined.iter_rows(named=True)
        }

    # Dollars before 2023, among peers reporting thousands as the form asked.
    peers = (("P-1", 1), ("P-2", 1), ("P-3", 1))
    early = _zip(tmp_path / "a.zip", "D-1", "14-NOV-2022", "30-SEP-2022", "", 1000, peers)
    found = units(early, "2022q4")
    assert found["D-1"] == ("dollars", "peers", 400_000.0)
    assert found["P-1"] == ("thousands", "form", 400_000.0)
    # Thousands after it, among peers in dollars.
    peers = (("P-1", 1000), ("P-2", 1000), ("P-3", 1000))
    late = _zip(tmp_path / "b.zip", "T-1", "14-NOV-2026", "30-SEP-2026", "", 1, peers)
    found = units(late, "01sep2026-30nov2026")
    assert found["T-1"] == ("thousands", "peers", 400_000.0)
    assert found["P-2"] == ("dollars", "form", 400_000.0)


def test_the_listing_orders_quarters_and_windows_by_their_first_day():
    page = (
        b'<a href="/files/structureddata/data/form-13f-data-sets/01dec2023-29feb2024_form13f.zip">'
        b'<a href="/files/structureddata/data/form-13f-data-sets/2023q4_form13f.zip">'
        b'<a href="/files/structureddata/data/form-13f-data-sets/2013q2_form13f.zip">'
    )
    found = form13f.packages(page)
    assert list(found) == ["2013q2", "2023q4", "01dec2023-29feb2024"]
    assert found["2013q2"].startswith("https://www.sec.gov/files/")
    assert form13f.start("01dec2023-29feb2024") == date(2023, 12, 1)


@pytest.fixture
def lake(tmp_path):
    try:
        return USLake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))


def test_refresh_reads_each_package_once(lake, exclude_period):
    base = b'<a href="/files/structureddata/data/form-13f-data-sets/'
    pages = {"page": base + b'2022q4_form13f.zip">'}

    def transport(url, headers, timeout):
        assert url == form13f.LISTING_URL
        return Response(200, pages["page"])

    downloads: list[str] = []

    def download(policy, url, target):
        downloads.append(url)
        if "2022q4" in url:
            _zip(target, "0000950123-22-000001", "14-NOV-2022", "30-SEP-2022")
        else:
            _zip(target, "0000950123-26-000001", "14-NOV-2026", "30-SEP-2026", scale=1000)
        return target.stat().st_size

    fetcher = Fetcher({"sec": Policy("sec")}, transport=transport, sleep=lambda _: None)
    report = Report()
    with exclude_period(lake, "institutional_holdings", date(2022, 11, 14)):
        holdings.refresh(lake, fetcher, report, download=download)
        assert not downloads
    holdings.refresh(lake, fetcher, report, download=download)
    assert not report.failures and len(downloads) == 1
    pages["page"] += base + b'01sep2026-30nov2026_form13f.zip">'
    with exclude_period(lake, "institutional_reports", date(2026, 11, 14)):
        holdings.refresh(lake, fetcher, report, download=download)
        assert len(downloads) == 1 and "2026Q4" in report.notes[-1]
    holdings.refresh(lake, fetcher, Report(), download=download)
    assert len(downloads) == 2 and downloads[1].endswith("01sep2026-30nov2026_form13f.zip")
    stored = lake.load("institutional_holdings")
    assert stored.group_by("package").agg(pl.col("value").sum()).sort("package").rows() == [
        ("01sep2026-30nov2026", 400_000.0),
        ("2022q4", 400_000.0),
    ]
    assert set(lake.load("institutional_reports")["cik"]) == {MANAGER}
    # Known from the end of the day it was filed.
    assert lake.load("institutional_holdings", as_of="2026-11-13").height == 3
    holdings.refresh(lake, fetcher, Report(), download=download)
    assert len(downloads) == 2
