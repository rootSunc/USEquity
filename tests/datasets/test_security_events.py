from datetime import date

import polars as pl

from usequity.datasets.securities.when_issued import fold
from usequity.datasets.security_events import derive, last_bars

D = date


def _attributes(rows):
    return pl.DataFrame(
        rows,
        schema={
            "symbol": pl.String,
            "start_date": pl.Date,
            "end_date": pl.Date,
            "security_id": pl.String,
            "start_basis": pl.String,
            "status": pl.String,
            "basis": pl.String,
            "line": pl.String,
        },
        orient="row",
    )


def _securities(rows):
    return pl.DataFrame(
        rows,
        schema={
            "security_id": pl.String,
            "symbol": pl.String,
            "asset_type": pl.String,
            "cik": pl.String,
            "active": pl.Boolean,
            "delist_date": pl.Date,
        },
        orient="row",
    )


FILINGS = {
    "cik": pl.String,
    "accession": pl.String,
    "form": pl.String,
    "filed": pl.Date,
    "items": pl.String,
}


def test_when_issued_lines_join_the_security_holding_their_ticker_after():
    attributes = _attributes(
        [
            ("JCI", None, None, "S1", "unknown", "listed", "directory", None),
            ("JCIw", None, D(2016, 10, 31), "W1", "unknown", "delisted", "directory", None),
            ("ZZw", None, D(2010, 1, 1), "W2", "unknown", "delisted", "directory", None),
        ]
    ).drop("line")
    securities = _securities(
        [
            ("S1", "JCI", "CS", "1", True, None),
            ("W1", "JCIw", "CS", None, False, D(2016, 10, 31)),
            ("W2", "ZZw", None, None, False, D(2010, 1, 1)),
        ]
    )
    out, kept, moved = fold(attributes, securities)
    rows = {row["symbol"]: row for row in out.iter_rows(named=True)}
    assert moved == 1
    assert (rows["JCIw"]["security_id"], rows["JCIw"]["line"], rows["JCIw"]["status"]) == (
        "S1",
        "when_issued",
        "renamed",
    )
    # Nobody held ZZ: the line keeps its own security.
    assert rows["ZZw"]["security_id"] == "W2" and rows["JCI"]["line"] == "regular"
    assert sorted(kept["security_id"].to_list()) == ["S1", "W2"]


def test_events_list_listings_renames_and_delisting_reasons():
    attributes = _attributes(
        [
            ("FB", None, D(2022, 6, 8), "S1", "unknown", "renamed", "name_change", "regular"),
            ("META", D(2022, 6, 9), None, "S1", "stated", "listed", "name_change", "regular"),
            (
                "NEWCO",
                D(2019, 3, 1),
                D(2023, 5, 1),
                "S2",
                "first_bar",
                "delisted",
                "directory",
                "regular",
            ),
            (
                "SPAC",
                D(2021, 1, 4),
                D(2022, 12, 1),
                "S3",
                "first_bar",
                "delisted",
                "directory",
                "regular",
            ),
            ("NOCIK", None, D(2020, 1, 2), "S4", "unknown", "delisted", "directory", "regular"),
            ("OLDA", None, D(2018, 4, 1), "S5", "unknown", "delisted", "directory", "regular"),
            ("NEWA", D(2018, 4, 2), None, "S6", "stated", "listed", "directory", "regular"),
            (
                "NEWCOw",
                None,
                D(2019, 2, 28),
                "S2",
                "unknown",
                "renamed",
                "directory",
                "when_issued",
            ),
        ]
    )
    securities = _securities(
        [
            ("S1", "META", "CS", "10", True, None),
            ("S2", "NEWCO", "CS", "20", False, D(2023, 5, 1)),
            ("S3", "SPAC", "CS", "30", False, D(2022, 12, 1)),
            ("S4", "NOCIK", "CS", None, False, D(2020, 1, 2)),
            ("S5", "OLDA", "CS", "50", False, D(2018, 4, 1)),
            ("S6", "NEWA", "CS", "50", True, None),
        ]
    )
    filings = pl.DataFrame(
        [
            ("20", "a1", "8-K", D(2023, 4, 30), "2.01,3.01"),
            ("20", "a0", "8-K", D(2023, 1, 5), "1.03"),
            ("20", "a2", "DEFM14A", D(2023, 2, 1), None),
            ("30", "b1", "8-K", D(2022, 11, 1), "8.01"),
            ("50", "c1", "8-K", D(2018, 3, 1), "5.03"),
        ],
        schema=FILINGS,
        orient="row",
    )
    issuers = pl.DataFrame({"cik": ["20", "30", "50"], "sic": ["7372", "6770", "1000"]})
    bars = pl.DataFrame(
        {
            "symbol": ["NEWCO", "NEWCO", "NEWCOw"],
            "trade_date": [D(2023, 4, 28), D(2019, 3, 1), D(2019, 2, 28)],
        }
    )
    events = derive(attributes, securities, filings, issuers, last_bars(attributes, bars))
    rows = {(row["security_id"], row["event_type"]): row for row in events.iter_rows(named=True)}
    assert rows[("S1", "rename")]["event_date"] == D(2022, 6, 9)
    assert (rows[("S1", "rename")]["symbol"], rows[("S1", "rename")]["new_symbol"]) == (
        "FB",
        "META",
    )
    assert ("S1", "listing") not in rows  # its start is not known
    assert (rows[("S2", "listing")]["event_date"], rows[("S2", "listing")]["basis"]) == (
        D(2019, 3, 1),
        "first_bar",
    )
    newco = rows[("S2", "delisting")]
    # A merger proxy outranks the 8-K 1.03; the deciding filing is the latest 8-K 2.01.
    assert (newco["reason"], newco["accession"], newco["form"]) == ("merger", "a1", "8-K")
    assert newco["last_trade"] == D(2023, 4, 28)
    assert rows[("S3", "delisting")]["reason"] == "spac_liquidation"
    assert rows[("S4", "delisting")]["reason"] == "no_cik"
    old = rows[("S5", "delisting")]
    assert (old["reason"], old["successor"]) == ("continues", "S6")
    assert not any(row["symbol"] == "NEWCOw" for row in events.iter_rows(named=True))


def test_an_undated_delisting_is_dated_from_the_last_bar():
    attributes = _attributes(
        [
            ("APC", None, None, "S1", "unknown", "delisted", "directory", "regular"),
            ("GONE", None, None, "S2", "unknown", "delisted", "directory", "regular"),
            ("OLDX", None, D(2022, 1, 3), "S3", "unknown", "delisted", "directory", "regular"),
        ]
    )
    securities = _securities(
        [
            # Anadarko: inactive in the reference list, without a date.
            ("S1", "APC", "CS", "1", False, None),
            ("S2", "GONE", "CS", "2", False, None),
            # Its issuer's other stock ended earlier, so nothing continues.
            ("S3", "OLDX", "CS", "1", False, D(2022, 1, 3)),
        ]
    )
    filings = pl.DataFrame(
        [("1", "m1", "8-K", D(2019, 8, 8), "2.01")], schema=FILINGS, orient="row"
    )
    issuers = pl.DataFrame({"cik": ["1", "2"], "sic": ["1311", "1000"]})
    bars = pl.DataFrame({"symbol": ["APC", "OLDX"], "trade_date": [D(2019, 8, 8), D(2021, 12, 31)]})
    events = derive(attributes, securities, filings, issuers, last_bars(attributes, bars))
    rows = {row["security_id"]: row for row in events.iter_rows(named=True)}
    assert (rows["S1"]["event_date"], rows["S1"]["last_trade"]) == (D(2019, 8, 9), D(2019, 8, 8))
    # Without a bar there is no day to give.
    assert "S2" not in rows
    # An inactive security of unknown end is no successor.
    assert rows["S3"]["reason"] != "continues"
