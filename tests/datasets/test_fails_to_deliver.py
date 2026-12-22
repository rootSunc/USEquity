"""fails_to_deliver and security_cusips: SEC's half-month files, and the CUSIP each names."""

from __future__ import annotations

import zipfile
from datetime import date
from pathlib import Path

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError
from equitylake_core.source import Fetcher, Policy, Response

from usequity import REGISTRY, USLake
from usequity.datasets import security_cusips
from usequity.datasets.fails_to_deliver import sec as fails
from usequity.health import Report
from usequity.steps import derivations
from usequity.steps import fails as step

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "sec" / "cnsfails.txt"
SINCE = date(2016, 1, 4)


def test_a_file_reads_its_rows_and_skips_its_trailer():
    found = fails.parse_fails(FIXTURE.read_bytes(), "202606a")
    assert found.height == 3
    googl = found.filter(pl.col("symbol") == "GOOGL").row(0, named=True)
    assert googl["cusip"] == "02079K305" and googl["price"] is None
    assert set(found["published"]) == {date(2026, 7, 15)}


def test_a_file_is_known_a_month_after_its_half_month_ends():
    assert fails.ends("202606a") == date(2026, 6, 15)
    assert fails.ends("202602b") == date(2026, 2, 28)
    assert fails.published("202606a") == date(2026, 7, 15)
    assert fails.published("202601b") == date(2026, 2, 28)
    assert fails.published("202612b") == date(2027, 1, 31)
    assert fails.published("200907") == date(2009, 8, 31)


def test_the_listing_orders_files_by_the_day_they_end():
    page = (
        b'<a href="/files/data/fails-deliver-data/cnsfails201910a_0.zip">'
        b'<a href="/files/node/add/data_distribution/cnsfails202003b.zip">'
        b'<a href="/files/data/fails-deliver-data/cnsfails200907.zip">'
        b'<a href="/files/data/fails-deliver-data/cnsfails201909b.zip">'
    )
    found = fails.packages(page)
    assert list(found) == ["200907", "201909b", "201910a", "202003b"]
    assert found["201910a"].endswith("cnsfails201910a_0.zip")


def _attributes(rows: list[tuple]) -> pl.DataFrame:
    return pl.DataFrame(
        rows,
        schema={
            "symbol": pl.String,
            "start_date": pl.Date,
            "end_date": pl.Date,
            "security_id": pl.String,
        },
        orient="row",
    ).with_columns(line=pl.lit("regular"))


def _fails(rows: list[tuple]) -> pl.DataFrame:
    return pl.DataFrame(
        rows,
        schema={"settlement_date": pl.Date, "cusip": pl.String, "symbol": pl.String},
        orient="row",
    )


def test_a_cusip_is_tied_to_the_security_its_ticker_named_that_day():
    attributes = _attributes(
        [
            ("BRK.B", None, None, "BRK"),
            # FB became META; a later security took FB.
            ("FB", None, date(2022, 6, 8), "META"),
            ("META", date(2022, 6, 9), None, "META"),
            ("FB", date(2023, 1, 3), None, "OTHER"),
        ]
    )
    found = security_cusips.derive(
        _fails(
            [
                (date(2026, 6, 1), "084670702", "BRKB"),
                (date(2021, 3, 1), "30303M102", "FB"),
                (date(2023, 3, 1), "30303M102", "META"),
                (date(2024, 3, 1), "30303M102", "META"),
                # Before the lake's first bar: not used.
                (date(2014, 3, 3), "111111111", "BRKB"),
            ]
        ),
        attributes,
        SINCE,
    )
    assert found.select("cusip", "security_id", "symbol", "days").rows() == [
        ("084670702", "BRK", "BRKB", 1),
        ("30303M102", "META", "META", 3),
    ]
    assert found["agreement"].to_list() == [1.0, 1.0]


def test_a_cusip_whose_days_disagree_is_left_out():
    attributes = _attributes([("AAA", None, None, "S-A"), ("BBB", None, None, "S-B")])
    rows = [(date(2020, 1, day), "222222222", "AAA") for day in range(2, 10)]
    rows += [(date(2020, 2, day), "222222222", "BBB") for day in range(3, 6)]
    rows += [(date(2020, 1, day), "333333333", "AAA") for day in range(2, 22)]
    rows += [(date(2020, 3, 2), "333333333", "BBB")]
    found = security_cusips.derive(_fails(rows), attributes, SINCE)
    assert found.select("cusip", "security_id").rows() == [("333333333", "S-A")]
    assert found["agreement"].round(3).to_list() == [round(20 / 21, 3)]


@pytest.fixture
def lake(tmp_path):
    try:
        return USLake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))


def test_refresh_reads_each_file_once_and_the_cusips_follow(lake, exclude_period):
    pages = {"page": b'<a href="/files/data/fails-deliver-data/cnsfails202606a.zip">'}

    def transport(url, headers, timeout):
        assert url == fails.LISTING_URL
        return Response(200, pages["page"])

    downloads: list[str] = []

    def download(policy, url, target):
        downloads.append(url)
        with zipfile.ZipFile(target, "w") as archive:
            # One file, and SEC does not always give it an extension.
            archive.writestr(target.stem, FIXTURE.read_bytes())
        return target.stat().st_size

    fetcher = Fetcher({"sec": Policy("sec")}, transport=transport, sleep=lambda _: None)
    report = Report()
    with exclude_period(lake, "fails_to_deliver", date(2026, 6, 9)):
        step.refresh(lake, fetcher, report, download=download)
        assert not downloads
    step.refresh(lake, fetcher, report, download=download)
    step.refresh(lake, fetcher, report, download=download)
    assert not report.failures and len(downloads) == 1
    assert lake.load("fails_to_deliver").height == 3
    assert lake.load("fails_to_deliver", as_of="2026-07-14").is_empty()

    with lake.write("identity") as write:
        write.put(
            "security_attributes",
            _attributes([("BRK.B", None, None, "BRK"), ("AAPL", None, None, "AAPL")]).with_columns(
                name=pl.lit(None, pl.String),
                asset_type=pl.lit("CS"),
                exchange=pl.lit("XNYS"),
                basis=pl.lit("directory"),
                start_basis=pl.lit("unknown"),
                status=pl.lit("listed"),
            ),
        )
        write.commit()
    assert derivations.due(lake, "security_cusips")
    step.rederive(lake, report)
    assert lake.load("security_cusips").select("cusip", "security_id").sort("cusip").rows() == [
        ("037833100", "AAPL"),
        ("084670702", "BRK"),
    ]
    assert not derivations.due(lake, "security_cusips")
