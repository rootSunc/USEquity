"""Cover-page share counts: reading a Notes package, and tying each count to its security."""

from __future__ import annotations

import zipfile
from datetime import UTC, date, datetime

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError
from equitylake_core.source import Fetcher, Policy, Response

from usequity import REGISTRY, USLake
from usequity.datasets.cover_pages import sec as notes
from usequity.datasets.shares_outstanding import derive
from usequity.health import Report
from usequity.steps import cover
from usequity.steps.shares import rederive

NUM = ["adsh", "tag", "version", "ddate", "qtrs", "uom", "dimh", "iprx", "value", "coreg"]
TXT = ["adsh", "tag", "version", "ddate", "qtrs", "dimh", "coreg", "value"]
SUB = ["adsh", "cik", "name", "form", "filed", "accepted"]


def _tsv(header: list[str], rows: list[tuple]) -> str:
    return "\n".join(["\t".join(header), *("\t".join(map(str, row)) for row in rows)]) + "\n"


def _package(path, *, num, txt, dim, sub):
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("num.tsv", _tsv(NUM, num))
        archive.writestr("txt.tsv", _tsv(TXT, txt))
        archive.writestr("dim.tsv", _tsv(["dimhash", "segments", "segt"], dim))
        archive.writestr("sub.tsv", _tsv(SUB, sub))
    return path


S = "EntityCommonStockSharesOutstanding"


def _alphabet_like(path):
    """Two listed classes and an unlisted one; a co-registrant's count; a fund's symbol."""
    return _package(
        path,
        num=[
            ("A1", S, "dei/2024", "20241025", 0, "shares", "0xa", 0, "5843000000", ""),
            ("A1", S, "dei/2024", "20241025", 0, "shares", "0xb", 0, "864000000", ""),
            ("A1", S, "dei/2024", "20241025", 0, "shares", "0xc", 0, "5534000000", ""),
            ("A1", S, "dei/2024", "20241025", 0, "shares", "0x0", 0, "7", "SubCo"),
            ("A1", "Revenues", "us-gaap/2024", "20240930", 1, "USD", "0x0", 0, "1", ""),
            ("F1", "OtherTag", "dei/2024", "20241031", 0, "shares", "0x0", 0, "1", ""),
        ],
        txt=[
            ("A1", "TradingSymbol", "dei/2024", "20241025", 0, "0xa", "", "GOOGL"),
            ("A1", "TradingSymbol", "dei/2024", "20241025", 0, "0xc", "", "GOOG"),
            ("A1", "Security12bTitle", "dei/2024", "20241025", 0, "0xa", "", "Class A Common"),
            ("F1", "TradingSymbol", "dei/2024", "20241031", 4, "0x0", "", "FUNDX"),
        ],
        dim=[
            ("0xa", "ClassOfStock=CommonClassA;", 0),
            ("0xb", "ClassOfStock=CommonClassB;", 0),
            ("0xc", "ClassOfStock=CapitalClassC;", 0),
        ],
        sub=[
            ("A1", "1652044", "ALPHABET", "10-Q", "20241030", "2024-10-29 16:05:00.0"),
            ("F1", "9", "FUND", "N-CSR", "20241031", "2024-10-31 09:00:00.0"),
        ],
    )


def test_a_package_gives_one_row_per_filing_and_class(tmp_path):
    rows = notes.extract(_alphabet_like(tmp_path / "p.zip"), "2024_10")
    assert rows.select("cik", "share_class", "shares", "symbols").rows() == [
        ("0001652044", "ClassOfStock=CapitalClassC", 5534000000.0, ["GOOG"]),
        ("0001652044", "ClassOfStock=CommonClassA", 5843000000.0, ["GOOGL"]),
        ("0001652044", "ClassOfStock=CommonClassB", 864000000.0, []),
    ]
    first = rows.row(0, named=True)
    assert first["as_of_date"] == date(2024, 10, 25) and first["form"] == "10-Q"
    # Accepted at 16:05 in New York.
    assert first["accepted_at"] == datetime(2024, 10, 29, 20, 5, tzinfo=UTC)
    assert rows["package"].unique().to_list() == ["2024_10"]


def test_listing_names_packages_from_the_floor_in_time_order():
    body = b"".join(
        f'<a href="/files/dera/data/financial-statement-notes-data-sets/{n}_notes.zip">'.encode()
        for n in ("2026_01", "2014q4", "2025q3", "2015q1", "2025_10")
    )
    assert notes.packages(body) == ["2015q1", "2025q3", "2025_10", "2026_01"]


D = date(2024, 5, 1)
#: symbol, security, issuer, name
LISTED = [
    ("BRK.A", "BA", "c-brk", "Berkshire Hathaway Class A"),
    ("BRK.B", "BB", "c-brk", "Berkshire Hathaway Class B"),
    ("SOLO", "SO", "c-solo", "Solo Inc"),
    ("TWOA", "TA", "c-two", "Two Inc Class A"),
    ("TWOB", "TB", "c-two", "Two Inc Class B"),
    ("ONEA", "OA", "c-one", "One Inc"),
    ("META", "ME", "c-meta", "Meta"),
    ("BF.B", "FB", "c-bf", "Brown-Forman Class B"),
    ("HSY", "HS", "c-hsy", "Hershey"),
    ("FITB", "FI", "c-fitb", "Fifth Third Bancorp"),
    ("FITB.PRK", "FK", "c-fitb", "Fifth Third Depositary Shares, Perpetual Preferred Series K"),
    ("GECC", "GE", "c-gecc", "Great Elm Capital Corp. Common Stock"),
    ("GECCZ", "GZ", "c-gecc", "Great Elm Capital Corp. 8.75% Notes due 2028"),
    ("SLG", "SL", "c-slg", "SL Green"),
    ("OTHER", "OT", "c-other", "A Fund That Took The Ticker Later"),
]
HISTORY = pl.DataFrame(
    {
        "symbol": [row[0] for row in LISTED],
        "start_date": [None] * len(LISTED),
        "end_date": [None] * len(LISTED),
        "security_id": [row[1] for row in LISTED],
        "line": [None] * len(LISTED),
    },
    schema_overrides={"start_date": pl.Date, "end_date": pl.Date},
)
SECURITIES = pl.DataFrame(
    {
        "security_id": [row[1] for row in LISTED],
        "cik": [row[2] for row in LISTED],
        "asset_type": ["ETF" if row[0] == "OTHER" else "CS" for row in LISTED],
        "name": [row[3] for row in LISTED],
    }
)
SPANS = pl.DataFrame(
    {
        "security_id": [row[1] for row in LISTED],
        "first_bar": [date(2016, 1, 4)] * len(LISTED),
        "last_bar": [date(2026, 11, 30)] * len(LISTED),
    }
)


def _cover(rows: list[tuple]) -> pl.DataFrame:
    """(cik, accession, filed, share_class, shares, symbols, titles)."""
    return pl.DataFrame(
        [
            (
                cik,
                acc,
                "10-K",
                filed,
                None,
                cls,
                filed if shares else None,
                shares,
                sym,
                tit,
                "p",
                "sec",
            )
            for cik, acc, filed, cls, shares, sym, tit in rows
        ],
        schema=notes.SCHEMA,
        orient="row",
    )


NO_FACTS = pl.DataFrame(
    schema={
        "cik": pl.String,
        "accession": pl.String,
        "form": pl.String,
        "filed": pl.Date,
        "period_end": pl.Date,
        "value": pl.Float64,
    }
)
NO_FILINGS = pl.DataFrame(
    schema={"cik": pl.String, "accession": pl.String, "accepted_at": pl.Datetime("us", "UTC")}
)


def test_each_count_is_tied_by_the_most_direct_basis_that_applies():
    cover_rows = _cover(
        [
            # Both classes listed, symbols written with a dash.
            ("c-brk", "b1", D, "ClassOfStock=CommonClassA", 5.0, ["BRK-A"], []),
            ("c-brk", "b1", D, "ClassOfStock=CommonClassB", 2e9, ["BRK-B"], []),
            # One class listed: the only symbol carries no class, its title names A.
            ("c-one", "o1", D, "ClassOfStock=CommonClassA", 9.0, [], []),
            ("c-one", "o1", D, "ClassOfStock=CommonClassB", 1.0, [], []),
            ("c-one", "o1", D, "", None, ["ONEA"], ["Class A Common Stock"]),
            # Before symbols were tagged: the class is tied through the later filing.
            ("c-one", "o0", date(2017, 3, 1), "ClassOfStock=CommonClassA", 8.0, [], []),
            # A total beside class counts.
            ("c-meta", "m1", D, "ClassOfStock=CommonClassA", 2e9, ["META"], []),
            ("c-meta", "m1", D, "", 3e9, [], []),
            # The class letter written into the symbol.
            ("c-bf", "f1", D, "ClassOfStock=NonvotingCommonStock", 3e8, ["BFB"], []),
            # A class without a letter, its symbol and title tagged without a class.
            ("c-hsy", "h1", D, "ClassOfStock=CommonStock", 1.5e8, [], []),
            ("c-hsy", "h1", D, "ClassOfStock=CommonClassB", 5e7, [], []),
            ("c-hsy", "h1", D, "", None, ["HSY"], ["Common Stock, one dollar par value"]),
            # One count; the common stock's symbol beside a preferred's.
            ("c-fitb", "q1", D, "", 6.6e8, [], []),
            (
                "c-fitb",
                "q1",
                D,
                "CapitalUnitsByClass=CommonStockWithoutParValue",
                None,
                ["FITB"],
                [],
            ),
            (
                "c-fitb",
                "q1",
                D,
                "CapitalUnitsByClass=PreferredStockSeriesK",
                None,
                ["FITB PRK"],
                [],
            ),
            # Two letterless classes: one plain symbol and title cannot say which is listed.
            ("c-solo", "u1", D, "ClassOfStock=CommonUnits", 5e7, [], []),
            ("c-solo", "u1", D, "ClassOfStock=SubordinatedUnits", 1e8, [], []),
            ("c-solo", "u1", D, "", None, ["SOLO"], ["Common Units"]),
            # Two counts naming the same symbol: neither is kept.
            ("c-two", "w1", D, "ClassOfStock=CommonClassA", 4.0, ["TWOA"], []),
            ("c-two", "w1", D, "ClassOfStock=CommonClassX", 5.0, ["TWOA"], []),
            # A symbol that names another issuer's fund is not this filing's security.
            ("c-two", "x1", D, "ClassOfStock=CommonClassA", 4.0, ["OTHER"], []),
            # A count for consolidated entities does not make the plain count a total.
            ("c-slg", "l1", D, "", 7.1e7, [], []),
            ("c-slg", "l1", D, "ConsolidatedEntities=Subsidiaries", 3e5, [], []),
        ]
    )
    facts = pl.DataFrame(
        {
            "cik": ["c-solo", "c-two", "c-gone", "c-brk", "c-gecc"],
            "accession": ["s1", "t1", "g1", "b1", "e1"],
            "form": ["10-Q"] * 5,
            "filed": [D] * 5,
            "period_end": [D] * 5,
            "value": [100.0, 50.0, 1.0, 9.0, 1.4e7],
        }
    )
    accepted = datetime(2024, 5, 1, 21, tzinfo=UTC)
    filings = pl.DataFrame(
        {"cik": ["c-solo"], "accession": ["s1"], "accepted_at": [accepted]},
        schema=NO_FILINGS.schema,
    )
    found = derive(cover_rows, facts, filings, HISTORY, SECURITIES, SPANS)
    got = {
        (row["accession"], row["share_class"].removeprefix("ClassOfStock=")): (
            row["security_id"],
            row["basis"],
            row["flags"],
        )
        for row in found.iter_rows(named=True)
    }
    assert got == {
        ("b1", "CommonClassA"): ("BA", "cover_symbol", []),
        ("b1", "CommonClassB"): ("BB", "cover_symbol", []),
        ("o1", "CommonClassA"): ("OA", "title", []),
        ("o1", "CommonClassB"): (None, None, ["class_not_mapped"]),
        ("o0", "CommonClassA"): ("OA", "class_map", []),
        ("m1", "CommonClassA"): ("ME", "cover_symbol", []),
        ("m1", ""): (None, None, ["total_of_classes"]),
        ("s1", ""): ("SO", "sole_listed", []),
        ("t1", ""): (None, None, ["classes_not_split"]),
        ("g1", ""): (None, None, ["no_listed_security"]),
        ("f1", "NonvotingCommonStock"): ("FB", "cover_symbol", []),
        ("h1", "CommonStock"): ("HS", "title", []),
        ("h1", "CommonClassB"): (None, None, ["class_not_mapped"]),
        ("q1", ""): ("FI", "common_class", []),
        ("x1", "CommonClassA"): (None, None, ["class_not_mapped"]),
        ("l1", ""): ("SL", "sole_listed", []),
        ("l1", "ConsolidatedEntities=Subsidiaries"): (None, None, ["class_not_mapped"]),
        ("u1", "CommonUnits"): (None, None, ["class_not_mapped"]),
        ("u1", "SubordinatedUnits"): (None, None, ["class_not_mapped"]),
        ("w1", "CommonClassA"): (None, None, ["tie_ambiguous"]),
        ("w1", "CommonClassX"): (None, None, ["tie_ambiguous"]),
        # The notes the master typed as common stock do not count as a second listing.
        ("e1", ""): ("GE", "sole_listed", []),
    }
    # companyfacts fills only filings the cover pages lack, and takes acceptance from filings.
    solo = found.filter(pl.col("accession") == "s1").row(0, named=True)
    assert solo["source"] == "companyfacts" and solo["accepted_at"] == accepted
    assert found.filter(pl.col("accession") == "b1")["source"].unique().to_list() == ["sec_notes"]


@pytest.fixture
def lake(tmp_path):
    try:
        return USLake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))


def test_packages_are_read_once_and_counts_derived_once_per_change(lake, tmp_path):
    listing = b'<a href="/files/dera/data/financial-statement-notes-data-sets/2024_10_notes.zip">'
    asked: list[str] = []

    def transport(url, headers, timeout):
        asked.append(url)
        return Response(200, listing)

    fetcher = Fetcher({"sec": Policy("sec")}, transport=transport, sleep=lambda s: None)
    source = _alphabet_like(tmp_path / "source.zip")

    def download(policy, url, target):
        asked.append(url)
        target.write_bytes(source.read_bytes())
        return target.stat().st_size

    report = Report()
    cover.refresh(lake, fetcher, report, download=download)
    cover.refresh(lake, fetcher, report, download=download)
    assert [url.rsplit("/", 1)[-1] for url in asked].count("2024_10_notes.zip") == 1
    assert lake.load("cover_pages").height == 3
    assert not list((lake.root / "staging").iterdir())

    with lake.write("seed") as write:
        write.replace(
            "security_attributes",
            pl.DataFrame(
                {
                    "symbol": ["GOOGL", "GOOG"],
                    "start_date": [None, None],
                    "end_date": [None, None],
                    "security_id": ["GA", "GC"],
                    "basis": ["stated"] * 2,
                    "start_basis": ["unknown"] * 2,
                    "status": ["listed"] * 2,
                    "line": ["regular"] * 2,
                },
                schema_overrides={"start_date": pl.Date, "end_date": pl.Date},
            ),
        )
        write.commit()
    report = Report()
    rederive(lake, report)
    assert len(report.commits) == 1
    stored = lake.load("shares_outstanding").sort("share_class")
    assert stored.select("security_id", "basis").rows() == [
        ("GC", "cover_symbol"),
        ("GA", "cover_symbol"),
        (None, None),
    ]
    rederive(lake, report)
    assert len(report.commits) == 1
