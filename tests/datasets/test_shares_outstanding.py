"""Cover-page share counts: reading a Notes package, and tying each count to its security."""

from __future__ import annotations

import zipfile
from datetime import UTC, date, datetime, timedelta

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError
from equitylake_core.source import Fetcher, Policy, Response

from usequity import REGISTRY, USLake
from usequity.datasets import valuation_metrics
from usequity.datasets.cover_pages import sec as notes
from usequity.datasets.shares_outstanding import derive, usable
from usequity.datasets.shares_outstanding.depositary import american, per_security, ratio
from usequity.datasets.shares_outstanding.units import errors
from usequity.datasets.valuation_metrics.derive import (
    _prepare_tied_shares,
    _prepare_unlisted_shares,
)
from usequity.health import Report
from usequity.query.universe import _counts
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
                datetime(filed.year, filed.month, filed.day, 14, tzinfo=UTC),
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
            # The later filing cannot supply a missing symbol retrospectively.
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
            "value": [150.0, 50.0, 1.0, 9.0, 1.4e7],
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
        ("o0", "CommonClassA"): (None, None, ["class_not_mapped"]),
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


@pytest.mark.parametrize(
    ("title", "shares"),
    [
        ("American Depositary Shares, each representingone ordinary share, nominal value", 1),
        ("American Depositary Shares, each representing tenordinary shares", 10),
        ("ADSs, each representing ten thousand (10,000) Ordinary Shares", 10_000),
        ("ADSs, each representing eight hundred Ordinary Shares", 800),
        ("ADSs, each representing one hundred and fifty ordinary shares", 150),
        ("AmericanDepositaryShares,eachrepresenting five-hundred Ordinary Shares*", 500),
        ("American depositary shares, each representing 4,800 Class A ordinary shares", 4800),
        ("ADSs, each ADS represents four and one half (4.5) Class A ordinary shares", 4.5),
        ("American Depositary Shares (each representing 1/2 of a share of Common Stock)", 0.5),
        ("American Depositary Shares, each representing one-half of one ordinary share", 0.5),
        ("ADSs, every two (2) ADSs representing one (1) Class A Ordinary Share", 0.5),
        ("American depositary shares, every two ADSs representing three shares", 1.5),
        ("American Depositary Shares, each representing five", 5),
        ("American Depositary Shares, each representing four 25p ordinary shares", 4),
        # The word and the numeral disagree, two ratios, or none.
        ("ADSs, each representing five (6) ordinary shares", None),
        ("ADSs, each representing 200 shares (each representing 10 shares before)", None),
        ("American Depositary Shares representing Ordinary Shares", None),
        ("American Depositary Shares", None),
    ],
)
def test_a_title_gives_the_shares_one_ads_represents(title, shares):
    assert american(title)
    assert ratio(title) == shares


def test_a_bank_preferred_in_depositary_form_is_not_an_american_depositary_share():
    assert not american("Depositary Shares, each representing a 1/1,000th interest in a share")


def test_the_title_beside_the_ticker_decides():
    plc = "Ordinary Shares each represented by American Depositary Shares"
    # Carnival Corporation's cover also lists the plc's ADSs.
    assert per_security(["Common Stock ($0.01 par value)"], [plc], typed=False) == 1
    assert per_security(["American Depositary Shares"], ["Common Stock"], typed=False) is None
    assert per_security(None, None, typed=False) == 1
    assert per_security(None, None, typed=True) is None
    assert per_security(["Common Stock"], ["ADSs, each representing 5 shares"], typed=True) == 5


FOREIGN_LISTED = [
    ("TSM", "TS", "c-tsm", "ADRC"),
    ("OLDA", "OL", "c-old", "ADRC"),
    ("OPRA", "OP", "c-op", "CS"),
    ("CCL", "CC", "c-ccl", "CS"),
    ("NG", "NO", "c-nova", "CS"),
]
FOREIGN_HISTORY = pl.DataFrame(
    [(symbol, None, None, sid, None) for symbol, sid, _, _ in FOREIGN_LISTED],
    schema={
        "symbol": pl.String,
        "start_date": pl.Date,
        "end_date": pl.Date,
        "security_id": pl.String,
        "line": pl.String,
    },
    orient="row",
)
FOREIGN_SECURITIES = pl.DataFrame(
    [(sid, cik, kind, symbol) for symbol, sid, cik, kind in FOREIGN_LISTED],
    schema=["security_id", "cik", "asset_type", "name"],
    orient="row",
)
FOREIGN_SPANS = pl.DataFrame(
    {
        "security_id": [row[1] for row in FOREIGN_LISTED],
        "first_bar": [date(2016, 1, 4)] * len(FOREIGN_LISTED),
        "last_bar": [date(2026, 11, 30)] * len(FOREIGN_LISTED),
    }
)


def _derive_foreign(rows):
    return derive(
        _cover(rows), NO_FACTS, NO_FILINGS, FOREIGN_HISTORY, FOREIGN_SECURITIES, FOREIGN_SPANS
    )


def test_depositary_shares_get_their_covers_ratio_or_a_flag():
    ads = "American Depositary Shares, each representing "
    found = _derive_foreign(
        [
            ("c-tsm", "t1", D, "", 25e9, ["TSM"], [ads + "five common shares"]),
            ("c-old", "o1", D, "", 1e9, ["OLDA"], ["American Depositary Shares"]),
            ("c-op", "p1", D, "", 2e8, ["OPRA"], [ads + "two ordinary shares"]),
            ("c-ccl", "k1", D, "", 1.2e9, [], []),
            ("c-ccl", "k1", D, "ClassOfStock=CommonStock", None, ["CCL"], ["Common Stock"]),
            ("c-ccl", "k1", D, "LegalEntity=Plc", None, ["CUK"], [ads.split(",")[0]]),
            # National Grid: its London ticker is NovaGold's here.
            ("c-grid", "g1", D, "ClassOfStock=Ads", None, ["NGG"], [ads + "five shares"]),
            ("c-grid", "g1", D, "ClassOfStock=OrdinaryShares", 5e9, ["NG"], ["Ordinary Shares"]),
        ]
    )
    counted = found.filter(pl.col("shares").is_not_null())
    got = {
        r["accession"]: (r["security_id"], r["shares_per_security"], r["flags"])
        for r in counted.iter_rows(named=True)
    }
    assert got == {
        "t1": ("TS", 5.0, []),
        "o1": ("OL", None, ["ads_ratio_unknown"]),
        "p1": ("OP", 2.0, []),
        "k1": ("CC", 1.0, []),
        "g1": (None, None, ["class_not_mapped"]),
    }
    assert counted.filter(pl.col("accession") == "t1")["shares"].item() == 25e9  # as reported
    fit = _counts(counted.with_columns(as_of_date=pl.lit(date(2023, 12, 31))))
    assert dict(fit.select("security_id", "shares").rows()) == {"TS": 5e9, "OP": 1e8, "CC": 1.2e9}
    # The ratio is as of the filing, so ADS splits before it are already in it.
    assert dict(fit.select("security_id", "base").rows()) == {
        "TS": D,
        "OP": D,
        "CC": date(2023, 12, 31),
    }
    assert _prepare_tied_shares(counted).select("security_id", "shares_raw").rows() == [
        ("CC", 1.2e9),
        ("OP", 1e8),
        ("TS", 5e9),
    ]


def _series(*counts, security="S", start=0):
    return pl.DataFrame(
        [
            (start + i, "c", "", security, D + timedelta(days=90 * i), None, f"a{i:03}", float(n))
            for i, n in enumerate(counts)
        ],
        schema={
            "_row": pl.UInt32,
            "cik": pl.String,
            "share_class": pl.String,
            "security_id": pl.String,
            "filed": pl.Date,
            "accepted_at": pl.Datetime("us", "UTC"),
            "accession": pl.String,
            "shares": pl.Float64,
        },
        orient="row",
    )


@pytest.mark.parametrize(
    ("counts", "wrong"),
    [
        # One filing in the wrong unit (PKG, SNDX), first, last, and a run of them (CCRN).
        ([89.9e6, 89.8e6, 89.8e9, 89.8e6, 89.8e6], [2]),
        ([60.2e6, 68442.572, 68.8e6], [1]),
        # A first report has no baseline. The lower scale is confirmed by its second report.
        ([112.7e9, 110.9e6, 111.2e6, 111.5e6], [1]),
        ([89.9e6, 89.8e6, 89.8e6, 89.2e9], [3]),
        ([37.4e6, 37.5e6, 37.5e9, 37.6e9, 38.0e9, 38.1e6, 38.2e6, 38.3e6], [2, 3, 4]),
        # Good and wrong filings in turn (LTRX): the good one between is kept.
        ([35.0e6, 35.1e6, 34.8e9, 35.1e6, 36.2e9, 36.5e6, 36.6e6], [2, 4]),
        # Conflicting reports suspend the new count without rewriting the first.
        ([34604.0, 58.1e6], [1]),
        # What a parent holds after a merger, or before a listing, is not the listed count.
        ([147e6, 148e6, 100.0, 100.0], [2, 3]),
        ([1000.0, 64.4e6, 64.5e6], [0]),
        # Real changes: a split, a merger, a listing that grew the count 1,786 times.
        ([10e6, 10e6, 40e6, 41e6], []),
        ([10e6, 10e6, 25e6, 26e6], []),
        ([1.31e6, 1.31e6, 1.31e6, 2.34e9, 2.34e9], []),
        # Confirmation of a consolidation takes effect only at the confirming filing.
        ([1.20e9, 1.20e9, 1.38e9, 1.43e9, 1.85e9, 3.33e10, 3.33e10, 3.57e7, 3.85e7], [7]),
        ([1e6, 1e9, 1e9, 1e9, 1e9], [1, 2, 3]),
        # A reverse split hides the round factor (BIOL).
        ([153e6, 6.2e6, 6.9e6, 7.2e6, 26.3e9, 27.7e6, 1.04e6, 2.3e6], [4]),
        ([0.0, 5e6, 5.1e6], []),
    ],
)
def test_counts_in_the_wrong_unit_are_told_from_real_changes(counts, wrong):
    assert sorted(errors(_series(*counts)).to_list()) == wrong


def test_each_security_is_judged_by_its_own_counts():
    mixed = pl.concat([_series(5e6, 5e6, 5e6), _series(5e9, 5e9, 5e9, security="T", start=10)])
    assert errors(mixed).is_empty()


def test_a_later_filing_cannot_reprice_an_earlier_session():
    days = [date(2024, m, 3) for m in (1, 4, 7, 10)] + [date(2025, 1, 3)]
    quantities = [100e6, 100e6, 100e6, 100e3, 100e3]
    covers = _cover(
        [
            ("c-solo", f"s{i}", d, "", n, ["SOLO"], [])
            for i, (d, n) in enumerate(zip(days, quantities, strict=True))
        ]
    )
    session = date(2024, 10, 7)
    bars = pl.DataFrame(
        {"trade_date": [session, days[-1]], "symbol": ["SOLO"] * 2, "close": [10.0] * 2}
    )

    def compute(rows):
        shares = derive(rows, NO_FACTS, NO_FILINGS, HISTORY, SECURITIES, SPANS)
        values = valuation_metrics.derive(
            bars, pl.DataFrame(), SECURITIES, HISTORY, shares, pl.DataFrame(), NO_FILINGS
        )
        return shares, values

    before, initial = compute(covers.head(4))
    after, revised = compute(covers.reverse())
    assert initial["market_cap"][0] == 1e9
    assert revised.head(1).equals(initial.head(1))
    assert after.head(4).equals(before)
    assert _counts(after).filter(pl.col("known") < session).equals(_counts(before))
    # The next filing can confirm the consolidation for its own session.
    assert revised["market_cap"][1] == 1e6


def test_class_mapping_uses_only_evidence_known_at_acceptance():
    cls = "ClassOfStock=CommonClassA"
    cover = _cover(
        [
            ("c-one", "early", D, cls, 1e6, [], []),
            ("c-one", "map", D, cls, 1e6, ["ONEA"], []),
            ("c-one", "late", D, cls, 1e6, [], []),
        ]
    ).with_columns(
        accepted_at=pl.Series([datetime(2024, 5, 1, h, tzinfo=UTC) for h in (14, 16, 18)])
    )
    result = derive(cover.reverse(), NO_FACTS, NO_FILINGS, HISTORY, SECURITIES, SPANS)
    assert dict(result.select("accession", "basis").rows()) == {
        "early": None,
        "map": "cover_symbol",
        "late": "class_map",
    }


def test_unit_flags_depend_only_on_already_known_counts():
    for counts in (
        [100e6, 100e6, 100e6, 100e3, 100e3, 100e3],
        [35e6, 35e9, 36e6, 38e9, 38e6],
        [112.7e9, 110.9e6, 111.2e6, 111.5e6],
    ):
        series = _series(*counts)
        final = set(errors(series.reverse()))
        for n in range(1, len(counts)):
            assert set(errors(series.head(n))) == {i for i in final if i < n}


def test_late_acceptance_and_unknown_time_cannot_supply_a_reference_count():
    # Filing dates alone would treat the first count as the reference.
    rows = _series(1e9, 1e6, 1e6).with_columns(
        accepted_at=pl.Series([datetime(2025, 1, day, 14, tzinfo=UTC) for day in (3, 1, 2)])
    )
    assert errors(rows).to_list() == [0]
    undated = rows.with_columns(accepted_at=pl.when(pl.col("_row") != 0).then("accepted_at"))
    assert not set(errors(undated)) & {1, 2}


def test_missing_acceptance_cannot_supply_a_valuation_or_market_cap_rank():
    cover = _cover([("c-solo", "a", D, "", 1e6, ["SOLO"], [])]).with_columns(
        accepted_at=pl.lit(None, dtype=pl.Datetime("us", "UTC"))
    )
    shares = derive(cover, NO_FACTS, NO_FILINGS, HISTORY, SECURITIES, SPANS)
    assert shares.height == 1
    assert _counts(shares).is_empty()
    assert _prepare_tied_shares(shares).is_empty()


def test_a_wrong_unit_falls_back_to_the_last_good_count():
    quarters = [date(2023, 5, 1), date(2023, 8, 1), date(2023, 11, 1), date(2024, 2, 1)]
    counts = [1.20e9, 1.21e12, 1.22e9, 1.23e9]
    found = _derive_foreign(
        [
            ("c-ccl", f"q{i}", day, "", n, ["CCL"], ["Common Stock"])
            for i, (day, n) in enumerate(zip(quarters, counts, strict=True))
        ]
    )
    assert found["flags"].to_list() == [[], ["unit_error"], [], []]
    assert found["shares"].to_list() == counts
    assert usable(found)["filed"].to_list() == [quarters[0], *quarters[2:]]


def test_unlisted_classes_are_counted_in_depositary_shares_or_not_at_all():
    title = "American Depositary Shares, each representing two Class A shares"
    a, b = "ClassOfStock=CommonClassA", "ClassOfStock=CommonClassB"
    found = _derive_foreign(
        [
            ("c-tsm", "t1", D, a, 6e8, ["TSM"], [title]),
            ("c-tsm", "t1", D, b, 2e8, [], []),
            ("c-old", "o1", D, a, 6e8, ["OLDA"], ["American Depositary Shares"]),
            ("c-old", "o1", D, b, 2e8, [], []),
        ]
    )
    unlisted = _prepare_unlisted_shares(found)
    assert unlisted.select("cik", "unlisted_raw", "unlisted_base").rows() == [("c-tsm", 1e8, D)]


def test_rows_from_before_the_ratio_column_read_as_one_share_each():
    old = pl.DataFrame(
        {"shares": [7.0], "flags": [[]], "shares_per_security": [None]},
        schema={
            "shares": pl.Float64,
            "flags": pl.List(pl.String),
            "shares_per_security": pl.Float64,
        },
    )
    assert usable(old)["shares"].to_list() == [7.0]


def _issuer_case(filer, filer_name, reports, holder_names, *, symbols=("SOLO",), name=None):
    """One count *filer* gives on D for SOLO, and the periodic reports of SOLO's own issuer."""
    rows = _cover([(filer, "a1", D, "", 1e8, list(symbols), [])])
    filings = pl.DataFrame(
        [("c-solo", f"p{i}", None, "10-Q", day) for i, day in enumerate(reports)],
        schema={**NO_FILINGS.schema, "form": pl.String, "filed": pl.Date},
        orient="row",
    )
    issuers = pl.DataFrame(
        {
            "cik": [filer, "c-solo"] if filer != "c-solo" else [filer],
            "name": [filer_name, holder_names[0]] if filer != "c-solo" else [filer_name],
            "former_names": [[], holder_names[1:]] if filer != "c-solo" else [[]],
        },
        schema_overrides={"former_names": pl.List(pl.String)},
    )
    securities = SECURITIES.with_columns(
        name=pl.when(pl.col("security_id") == "SO")
        .then(pl.lit(name or holder_names[0]))
        .otherwise("name")
    )
    found = derive(rows, NO_FACTS, filings, HISTORY, securities, SPANS, issuers)
    return found.select("security_id", "flags").row(0)


def test_a_count_is_not_tied_to_a_security_whose_issuer_reports_for_itself():
    ford = ["Ford Motor Co"]
    # FutureFuel's cover says ``F``.
    assert _issuer_case("c-ff", "FutureFuel Corp.", [date(2024, 2, 6)], ford) == (
        None,
        ["symbol_of_other_issuer"],
    )
    # The same company under a new registrant, before it or after it stopped reporting.
    assert _issuer_case("c-new", "Ford Holdings", [date(2024, 2, 6)], ford)[0] == "SO"
    assert _issuer_case("c-ff", "FutureFuel Corp.", [date(2022, 2, 6)], ford)[0] == "SO"
    # Nothing filed later can decide.
    assert _issuer_case("c-ff", "FutureFuel Corp.", [date(2024, 8, 6)], ford)[0] == "SO"


def test_a_wrong_cik_in_the_reference_list_says_nothing_about_the_issuer():
    # Yahoo carried an oil producer's CIK: that company's reports untie nothing.
    assert (
        _issuer_case(
            "c-y", "Yahoo Inc", [date(2024, 2, 6)], ["Example Oil Co"], name="Yahoo! Inc."
        )[0]
        == "SO"
    )


def test_a_filer_of_another_name_is_not_tied_by_the_reference_cik_alone():
    # Guaranty Bancshares carried the CIK of the bank that bought it.
    buyer = ("c-solo", "Glacier Bancorp, Inc.", [], ["Glacier Bancorp, Inc."])
    assert _issuer_case(*buyer, symbols=(), name="Guaranty Bancshares, Inc.")[0] is None
    # A misspelt name, and a cover that names the security itself, are enough.
    assert (
        _issuer_case("c-solo", "Cenveo, Inc", [], ["x"], symbols=(), name="Cenevo, Inc.")[0] == "SO"
    )
    assert _issuer_case(*buyer, name="Guaranty Bancshares, Inc.")[0] == "SO"


def test_a_first_count_in_the_hundreds_of_billions_is_not_a_reference():
    # BioNTech's first annual reports count shares in thousands, twice over.
    rows = _series(226.8e9, 241.5e9, 243.2e6, 248.6e6).with_columns(shares_per_security=pl.lit(1.0))
    assert sorted(errors(rows).to_list()) == [0, 1]
    # Carnival's: an issue in between hides the round factor.
    assert errors(_series(684e6, 720e6, 775e6, 932e9, 932e9, 1.08e9)).to_list() == [3, 4]
