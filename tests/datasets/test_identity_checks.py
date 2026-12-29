from datetime import date, timedelta

import polars as pl

from usequity.datasets.securities import breaks, ciks, overlaps
from usequity.datasets.securities.source import ATTRIBUTES_SCHEMA, SECURITIES_SCHEMA
from usequity.datasets.securities.when_issued import fold


def _securities(rows: list[tuple]) -> pl.DataFrame:
    """(security_id, symbol, type, cik[, name])."""
    return pl.DataFrame(
        [
            {
                "security_id": row[0],
                "symbol": row[1],
                "asset_type": row[2],
                "cik": row[3],
                "name": row[4] if len(row) > 4 else None,
                "active": True,
                "source": "massive",
            }
            for row in rows
        ],
        schema=SECURITIES_SCHEMA,
    )


def _attributes(rows: list[tuple]) -> pl.DataFrame:
    """(symbol, start, end, security_id)."""
    return pl.DataFrame(
        [
            {
                "symbol": symbol,
                "start_date": start,
                "end_date": end,
                "security_id": sid,
                "start_basis": "unknown" if start is None else "stated",
                "status": "listed" if end is None else "renamed",
                "line": "regular",
            }
            for symbol, start, end, sid in rows
        ],
        schema=ATTRIBUTES_SCHEMA,
    )


def _spans(frame: pl.DataFrame) -> list[tuple]:
    return sorted(frame.select("symbol", "start_date", "end_date", "security_id").rows(), key=str)


def test_handovers_are_trimmed_to_one_ticker_a_day():
    securities = _securities([("S1", "NLOK", "CS", None), ("S2", "NYCB", "CS", None)])
    attributes = _attributes(
        [
            # SYMC's record ends on NLOK's first day: a stated start wins.
            ("SYMC", None, date(2019, 11, 5), "S1"),
            ("NLOK", date(2019, 11, 5), None, "S1"),
            # NYCB's start is not known, so it reaches back over NYB: it starts after NYB.
            ("NYB", None, date(2012, 11, 13), "S2"),
            ("NYCB", None, None, "S2"),
        ]
    )
    settled, kept, counts = overlaps.settle(attributes, securities, None)
    assert _spans(settled) == sorted(
        [
            ("NLOK", date(2019, 11, 5), None, "S1"),
            ("NYB", None, date(2012, 11, 13), "S2"),
            ("NYCB", date(2012, 11, 14), None, "S2"),
            ("SYMC", None, date(2019, 11, 4), "S1"),
        ],
        key=str,
    )
    assert counts == {"trimmed": 2, "dropped": 0, "split": 0}
    assert kept.height == 2


def test_a_stale_open_ticker_beside_the_one_trading_is_dropped():
    securities = _securities([("S1", "IRD", "CS", None)])
    attributes = _attributes(
        [("OCUP", date(2024, 10, 24), None, "S1"), ("IRD", date(2024, 10, 24), None, "S1")]
    )
    settled, _, counts = overlaps.settle(
        attributes, securities, lambda symbol, first, last: symbol == "IRD"
    )
    assert _spans(settled) == [("IRD", date(2024, 10, 24), None, "S1")]
    assert counts["dropped"] == 1


def test_lines_that_traded_side_by_side_become_securities_of_their_own():
    securities = _securities([("S1", "COLA", "CS", "0000000001")])
    attributes = _attributes(
        [("COLA", date(2025, 3, 17), None, "S1"), ("COLAR", date(2025, 3, 17), None, "S1")]
    )
    settled, kept, counts = overlaps.settle(attributes, securities, lambda *_: True)
    assert counts["split"] == 1
    split = settled.filter(pl.col("symbol") == "COLAR")["security_id"].item()
    assert split.startswith(overlaps.SPLIT_PREFIX)
    row = kept.filter(pl.col("security_id") == split).row(0, named=True)
    assert (row["symbol"], row["cik"]) == ("COLAR", None)


def test_dotted_when_issued_tickers_are_lines():
    securities = _securities([("S1", "BBWI", "CS", None)])
    attributes = _attributes(
        [("BBWI.WI", None, date(2021, 8, 2), "S1"), ("BBWI", date(2021, 8, 3), None, "S1")]
    )
    out, _, _ = fold(attributes, securities)
    lines = dict(out.select("symbol", "line").rows())
    assert lines == {"BBWI.WI": "when_issued", "BBWI": "regular"}


def test_a_cik_is_checked_against_sec():
    securities = _securities(
        [
            ("S1", "AAPL", "CS", "0000320193", "Apple Inc. Common Stock"),
            ("S2", "MEAS", "CS", "0000000002", "Measurement Specialties Inc"),
            ("S3", "SPAC", "CS", "0000000003", "Old Blank Check Corp"),
            ("S4", "PBT", "CS", "0000319654", "Permian Basin Royalty Trust"),
            ("S5", "META", "CS", "0001326801", "Meta Platforms"),
        ]
    )
    issuers = pl.DataFrame(
        {
            "cik": ["0000320193", "0000000002", "0000000003", "0000319654", "0002142855", "0001326801"],
            "name": ["Apple Inc.", "Champlain Investment Partners", "Shiny Robots Inc", "PBT", "PBT",
                     "Meta Platforms, Inc."],
            "former_names": [[], [], [], [], [], ["Facebook Inc"]],
            "tickers": [["AAPL"], [], [], [], ["PBT"], ["META"]],
        }
    )  # fmt: skip
    checked, counts = ciks.check(securities, issuers, filers={"0000000003"})
    by = {row["symbol"]: row for row in checked.iter_rows(named=True)}
    assert by["AAPL"]["cik_check"] == "ok" and by["AAPL"]["vendor_cik"] is None
    assert (by["MEAS"]["cik"], by["MEAS"]["cik_check"], by["MEAS"]["vendor_cik"]) == (
        None,
        "mismatch",
        "0000000002",
    )
    assert by["SPAC"]["cik_check"] == "name_only" and by["SPAC"]["cik"] == "0000000003"
    assert (by["PBT"]["cik"], by["PBT"]["cik_check"]) == ("0002142855", "sec_ticker")
    assert counts["ok"] == 2


def test_a_jump_after_a_bankruptcy_cuts_the_old_stock_off():
    securities = _securities(
        [
            ("S1", "GPOR", "CS", "0000874499"),
            ("S2", "DCTH", "CS", "0000000005"),
            ("S3", "RS", "CS", "0000000006"),
        ]
    )
    attributes = _attributes(
        [
            ("GPOR", None, None, "S1"),
            ("DCTH", None, None, "S2"),
            ("RS", None, None, "S3"),
        ]
    )
    bars = pl.DataFrame(
        {
            "symbol": ["GPOR", "GPOR", "DCTH", "DCTH", "RS", "RS"],
            "trade_date": [date(2021, 5, 17), date(2021, 5, 18), date(2020, 4, 30), date(2020, 5, 1),
                     date(2020, 1, 2), date(2020, 1, 3)],
            "close": [0.10, 52.0, 0.20, 15.0, 1.0, 20.0],
        }
    )  # fmt: skip
    actions = pl.DataFrame(
        {
            "symbol": ["RS"],
            "ex_date": [date(2020, 1, 3)],
            "action_type": ["reverse_split"],
            "split_from": [20.0],
            "split_to": [1.0],
        }
    )
    filings = pl.DataFrame(
        {
            "cik": ["0000874499", "0000000005", "0000000005"],
            "form": ["8-K", "8-A12B", "10-K"],
            "filed": [date(2020, 11, 13), date(2020, 4, 28), date(2015, 3, 1)],
            "items": ["1.03,9.01", None, None],
        }
    )
    candidates = breaks.jumps(bars, actions)
    assert candidates.filter(pl.col("symbol") == "RS")["explained"].to_list() == [True]
    found = breaks.find(attributes, securities, candidates, filings)
    # DCTH registered, but it reported before: moving up from the OTC market, not a new stock.
    assert found.select("symbol", "trade_date", "reason").rows() == [
        ("GPOR", date(2021, 5, 18), "bankruptcy")
    ]
    cut, kept = breaks.cut(attributes, securities, found)
    gpor = cut.filter(pl.col("symbol") == "GPOR").sort("start_date", nulls_last=False)
    old = f"{breaks.BREAK_PREFIX}S1.2021-05-18"
    assert gpor.select("start_date", "end_date", "security_id", "status").rows() == [
        (None, date(2021, 5, 17), old, "delisted"),
        (date(2021, 5, 18), None, "S1", "listed"),
    ]
    row = kept.filter(pl.col("security_id") == old).row(0, named=True)
    assert (row["cik"], row["active"], row["delist_date"]) == (
        "0000874499",
        False,
        date(2021, 5, 17),
    )


def _reporting(name="Raytheon Company", listed=False, forms=("10-Q",), others=(), kind="CS"):
    """The CIK and vendor CIK of a security traded 2016 to 2019 and given the older registrant's."""
    first, last = date(2016, 1, 4), date(2019, 12, 31)
    quarters = [date(year, month, 1) for year in range(2016, 2020) for month in (2, 5, 8, 11)]
    issuers = [
        ("0000000001", "RAYTHEON CO", []),
        ("0000000002", "RAYTHEON CO/", ["HUGHES AIRCRAFT CO"]),
    ]
    issuers += [(cik, "RAYTHEON CO /DE/", []) for cik in others]
    filed = [("0000000001", "10-K", date(1997, 3, 1)), ("0000000001", "SC 13G", quarters[0])]
    filed += [(cik, form, day) for cik in ("0000000002", *others) for form in forms
              for day in quarters]  # fmt: skip
    if name == "alive":
        name = "Raytheon"
        filed += [("0000000001", "4", first + timedelta(days=9 * n)) for n in range(60)]
    securities = _securities([("S1", "RTN", kind, "0000000001", name)]).with_columns(
        active=pl.lit(listed), cik_check=pl.lit("ok")
    )
    out = ciks.reporting(
        securities,
        pl.DataFrame(issuers, schema=["cik", "name", "former_names"], orient="row"),
        pl.DataFrame({"security_id": ["S1"], "first": [first], "last": [last]}),
        pl.DataFrame(filed, schema=["cik", "form", "filed"], orient="row"),
    )
    again = ciks.reporting(
        out,
        pl.DataFrame(issuers, schema=["cik", "name", "former_names"], orient="row"),
        pl.DataFrame({"security_id": ["S1"], "first": [first], "last": [last]}),
        pl.DataFrame(filed, schema=["cik", "form", "filed"], orient="row"),
    )
    assert again.equals(out)
    return out.select("cik", "vendor_cik").row(0)


def test_the_cik_is_of_the_registrant_that_reported_while_it_traded():
    assert _reporting() == ("0000000002", "0000000001")
    assert _reporting("Hughes Aircraft") == ("0000000002", "0000000001")
    unchanged = ("0000000001", None)
    assert _reporting("Raytheon Technologies") == unchanged  # another name
    assert _reporting(listed=True) == unchanged  # SEC's own list names it
    assert _reporting(forms=("4",)) == unchanged  # no reports either
    assert _reporting("alive") == unchanged  # insiders report: a co-registrant (Carnival plc)
    assert _reporting(others=("0000000003",)) == unchanged  # two could be it
    assert _reporting(kind="ETF") == unchanged  # funds file other reports


def test_a_numeral_tells_two_registrants_of_one_sponsor_apart():
    assert ciks._title("Research Alliance Corp. IV") != ciks._title("Research Alliance Corp V")
    assert ciks._title("BARD C R INC /NJ/") == ciks._title("BARD C R INC (PRED)")
    assert ciks._title("CR Bard Inc.") == ciks._title("BARD C R INC /NJ/")
