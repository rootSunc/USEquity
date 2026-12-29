"""Security identity: building intervals from evidence, and reading by security."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError

from usequity import REGISTRY, USLake
from usequity.datasets.securities import FLOOR, Rename, Ticker, build
from usequity.datasets.securities.source import (
    ATTRIBUTES_SCHEMA,
    SECURITIES_SCHEMA,
    rename,
    retired_records,
    ticker,
    traded_in,
)

RENAMED = date(2022, 6, 9)
META = Ticker("META", "Meta Platforms", "CS", "XNAS", "0001326801", "BBG000MM2P62")
FB_ETF = Ticker("FB", "A Buffer ETF", "ETF", "ARCX", figi="BBG01VRMNFB1")
TWTR = Ticker("TWTR", "Twitter", "CS", "XNYS", active=False, delisted=date(2022, 10, 31))


def _first(value):
    """A sort key for a start that may be unknown (empty): before every known one."""
    return (value is not None, value or date.min)


def _history(rows):
    return sorted(
        (
            (row["symbol"], row["start_date"], row["end_date"], row["security_id"], row["basis"])
            for row in rows
        ),
        key=lambda item: (item[0], _first(item[1])),
    )


def test_exchange_test_issues_never_create_security_intervals():
    test_record = Ticker("NTEST.A", active=False, delisted=RENAMED)
    securities, history = build(
        [META, test_record],
        [Rename("CTEST.G", "META", RENAMED), Rename("META", "NTEST.B", RENAMED)],
        retired=[Ticker("NTEST.C", active=False, delisted=RENAMED)],
    )
    assert [row["symbol"] for row in securities] == ["META"]
    assert _history(history) == [("META", None, None, "US0000001", "directory")]


def test_a_renamed_security_keeps_its_id_and_a_reused_ticker_gets_another():
    securities, history = build([META, FB_ETF, TWTR], [Rename("FB", "META", RENAMED)])
    assert _history(history) == [
        ("FB", None, date(2022, 6, 8), "US0000001", "name_change"),
        ("FB", RENAMED, None, "US0000002", "directory"),
        ("META", RENAMED, None, "US0000001", "name_change"),
        ("TWTR", None, date(2022, 10, 31), "US0000003", "directory"),
    ]
    by_id = {row["security_id"]: row for row in securities}
    assert (by_id["US0000001"]["symbol"], by_id["US0000001"]["name"]) == ("META", "Meta Platforms")
    assert by_id["US0000002"]["asset_type"] == "ETF" and by_id["US0000002"]["active"]
    assert by_id["US0000003"]["active"] is False
    assert by_id["US0000003"]["delist_date"] == date(2022, 10, 31)


def test_a_delisting_beside_a_name_change_is_the_name_change():
    old = Ticker("OLD", "Old Name", "CS", active=False, delisted=date(2021, 3, 2))
    _, history = build(
        [old, Ticker("NEW", "New Name", "CS")], [Rename("OLD", "NEW", date(2021, 3, 1))]
    )
    assert _history(history) == [
        ("NEW", date(2021, 3, 1), None, "US0000001", "name_change"),
        ("OLD", None, date(2021, 2, 28), "US0000001", "directory"),
    ]


def test_a_chain_of_changes_is_one_security_even_through_a_ticker_no_list_knows():
    _, history = build(
        [Ticker("CCC", "Third Name", "CS")],
        [Rename("AAA", "BBB", date(2020, 5, 1)), Rename("BBB", "CCC", date(2021, 5, 1))],
    )
    assert _history(history) == [
        ("AAA", None, date(2020, 4, 30), "US0000001", "name_change"),
        ("BBB", date(2020, 5, 1), date(2021, 4, 30), "US0000001", "name_change"),
        ("CCC", date(2021, 5, 1), None, "US0000001", "name_change"),
    ]


def test_one_figi_on_a_delisted_and_a_listed_ticker_is_one_security():
    gone = Ticker("AAA", figi="F1", active=False, delisted=date(2018, 5, 1))
    securities, history = build([gone, Ticker("BBB", "Now", figi="F1")], [])
    assert _history(history) == [
        ("AAA", None, date(2018, 5, 1), "US0000001", "directory"),
        ("BBB", date(2018, 5, 2), None, "US0000001", "figi"),
    ]
    assert [row["symbol"] for row in securities] == ["BBB"]
    # Two listed tickers with one FIGI stay two securities.
    securities, _ = build([Ticker("AAA", figi="F1"), Ticker("BBB", figi="F1")], [])
    assert len(securities) == 2


def test_an_open_interval_stops_where_the_tickers_next_one_starts():
    # AAA became BBB, and nothing says when BBB stopped; a second change later
    # put another security under BBB.
    _, history = build(
        [Ticker("DDD", "Other", "CS")],
        [Rename("AAA", "BBB", date(2020, 5, 1)), Rename("CCC", "BBB", date(2023, 5, 1))],
    )
    spans = {(row["symbol"], row["start_date"]): row["end_date"] for row in history}
    assert spans[("BBB", date(2020, 5, 1))] == date(2023, 4, 30)
    assert spans[("BBB", date(2023, 5, 1))] is None


def test_a_name_change_given_as_cusips_says_nothing_about_tickers():
    _, history = build([META], [Rename("007975113", "22112H119", date(2024, 8, 12))])
    assert _history(history) == [("META", None, None, "US0000001", "directory")]


def test_a_same_day_swap_keeps_the_ticker_that_traded():
    day = date(2024, 11, 5)
    glatfelter = Ticker(
        "GLT",
        "Glatfelter Corporation",
        "CS",
        cik="0000041719",
        figi="BBG001S5RLF3",
        share_class_figi="BBG001S5RLF3",
        active=False,
    )
    magnera = Ticker("MAGN", "Magnera Corporation", "CS", cik="0000041719")
    swap = [Rename("GLT", "MAGN", day), Rename("MAGN", "GLT", day)]

    def traded(symbol, first, last):
        return symbol == "GLT" and first <= date(2024, 11, 4) <= last

    securities, history = build([glatfelter, magnera], swap, traded=traded)
    assert [row["symbol"] for row in securities] == ["MAGN"]
    assert securities[0]["security_id"] == "BBG001S5RLF3"
    assert securities[0]["name"] == "Magnera Corporation"
    assert _history(history) == [
        ("GLT", None, date(2024, 11, 4), "BBG001S5RLF3", "name_change"),
        ("MAGN", day, None, "BBG001S5RLF3", "name_change"),
    ]


def test_a_reciprocal_rename_a_day_apart_keeps_the_ticker_that_traded():
    # Alpaca: GLT to MAGN and MAGN to GLT on 2024-11-04, then GLT to MAGN on
    # 11-05. GLT still traded on the 4th, so the later date is kept, and the
    # reverse change is a day earlier.
    glatfelter = Ticker(
        "GLT",
        "Glatfelter Corporation",
        "CS",
        cik="0000041719",
        figi="BBG001S5RLF3",
        share_class_figi="BBG001S5RLF3",
        active=False,
    )
    magnera = Ticker("MAGN", "Magnera Corporation", "CS", cik="0000041719")
    changes = [
        Rename("GLT", "MAGN", date(2024, 11, 4)),
        Rename("MAGN", "GLT", date(2024, 11, 4)),
        Rename("GLT", "MAGN", date(2024, 11, 5)),
    ]

    def traded(symbol, first, last):
        return symbol == "GLT" and first <= date(2024, 11, 4) and last >= date(2016, 1, 4)

    securities, history = build([glatfelter, magnera], changes, traded=traded)
    assert [row["symbol"] for row in securities] == ["MAGN"]
    assert securities[0]["security_id"] == "BBG001S5RLF3"
    assert _history(history) == [
        ("GLT", None, date(2024, 11, 4), "BBG001S5RLF3", "name_change"),
        ("MAGN", date(2024, 11, 5), None, "BBG001S5RLF3", "name_change"),
    ]


def test_a_true_same_day_swap_keeps_both_changes():
    day = date(2021, 6, 1)
    left = Ticker("AAA", "Left Co", "CS")
    right = Ticker("BBB", "Right Co", "CS")

    def traded(symbol, first, last):
        return symbol in {"AAA", "BBB"} and first <= date(2021, 5, 31) <= last

    _, history = build(
        [left, right], [Rename("AAA", "BBB", day), Rename("BBB", "AAA", day)], traded=traded
    )
    held = {(row["symbol"], row["end_date"], row["security_id"]) for row in history}
    left_id = next(
        row["security_id"] for row in history if row["symbol"] == "BBB" and row["end_date"] is None
    )
    right_id = next(
        row["security_id"] for row in history if row["symbol"] == "AAA" and row["end_date"] is None
    )
    assert left_id != right_id
    assert ("AAA", date(2021, 5, 31), left_id) in held
    assert ("BBB", date(2021, 5, 31), right_id) in held


def test_identifiers_survive_a_rebuild_with_new_evidence():
    _, first = build([META, FB_ETF, TWTR], [])
    stored = [
        (row["symbol"], row["start_date"], row["end_date"], row["security_id"]) for row in first
    ]
    ids = {row["symbol"]: row["security_id"] for row in first}
    newcomer = Ticker("ZZZ", "Newly Listed", "CS")
    _, second = build([META, FB_ETF, TWTR, newcomer], [Rename("FB", "META", RENAMED)], stored)
    now = {(row["symbol"], row["start_date"]): row["security_id"] for row in second}
    assert now[("META", RENAMED)] == ids["META"]
    assert now[("TWTR", None)] == ids["TWTR"]
    assert now[("FB", RENAMED)] == ids["FB"]
    # The FB of before the change is Meta's; the newcomer gets the next number.
    assert now[("FB", None)] == ids["META"]
    assert now[("ZZZ", None)] == "US0000004"


def test_vendor_records_become_tickers_and_renames():
    assert ticker(
        {
            "ticker": "TWTR",
            "name": "Twitter, Inc.",
            "type": "CS",
            "primary_exchange": "XNYS",
            "active": False,
            "composite_figi": "BBG000H6HNW3",
            "delisted_utc": "2022-10-31T04:00:00Z",
        }
    ) == Ticker(
        "TWTR", "Twitter, Inc.", "CS", "XNYS", None, "BBG000H6HNW3", None, False, date(2022, 10, 31)
    )
    assert rename(
        {"old_symbol": "FB", "new_symbol": "META", "process_date": "2022-06-09"}
    ) == Rename("FB", "META", RENAMED)


@pytest.fixture
def lake(tmp_path):
    try:
        lake = USLake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))
    securities, history = build([META, FB_ETF], [Rename("FB", "META", RENAMED)])
    days = [date(2022, 6, 7), date(2022, 6, 8), RENAMED, date(2022, 6, 10)]
    bars = pl.DataFrame(
        {
            "trade_date": days * 3,
            # META before the change was another fund; FB after it is the buffer ETF.
            "symbol": ["FB"] * 4 + ["META"] * 4 + ["ZZZ"] * 4,
            "close": [190.0, 196.0, 30.0, 31.0, 12.0, 12.5, 184.0, 175.0, 5.0, 5.0, 5.0, 5.0],
        }
    )
    with lake.write("seed") as write:
        write.replace("securities", pl.DataFrame(securities, schema=SECURITIES_SCHEMA))
        write.replace("security_attributes", pl.DataFrame(history, schema=ATTRIBUTES_SCHEMA))
        write.put("daily_bars", bars)
        write.commit()
    return lake


def test_a_symbol_names_a_security_through_all_its_tickers(lake):
    meta = lake.load("daily_bars", symbols=["META"], columns=["trade_date", "symbol", "close"])
    assert meta.rows() == [
        (date(2022, 6, 7), "FB", 190.0, "US0000001"),
        (date(2022, 6, 8), "FB", 196.0, "US0000001"),
        (RENAMED, "META", 184.0, "US0000001"),
        (date(2022, 6, 10), "META", 175.0, "US0000001"),
    ]
    # FB now is the fund that took the ticker over.
    assert lake.load("daily_bars", symbols=["FB"])["close"].to_list() == [30.0, 31.0]
    # FB as of the day before the change was the company.
    then = lake.load("daily_bars", symbols=["FB"], as_of="2022-06-08", end="2022-06-09")
    assert then["symbol"].to_list() == ["FB", "FB", "META"]


def test_traded_in_answers_whether_a_ticker_has_bars_between_two_days(lake):
    traded = traded_in(lake, ["FB", "META"])
    assert traded("FB", date(2022, 6, 8), date(2022, 6, 8))
    assert traded("FB", date(2022, 6, 1), date(2022, 6, 7))
    assert not traded("FB", date(2022, 6, 11), date(2022, 6, 30))
    assert not traded("FB", date(2022, 6, 1), date(2022, 6, 6))
    assert not traded("ZZZ", date(2022, 6, 7), date(2022, 6, 10))  # not asked for


def test_rows_no_interval_covers_are_kept_and_not_identified(lake):
    everything = lake.load("daily_bars", start="2022-06-08", end="2022-06-08")
    assert everything.select("symbol", "security_id").rows() == [
        ("FB", "US0000001"),
        ("META", None),
        ("ZZZ", None),
    ]
    # A ticker the history does not know still reads, under itself.
    assert lake.load("daily_bars", symbols=["ZZZ"]).height == 4
    assert lake.load("daily_bars", symbols=["ZZZ"])["security_id"].to_list() == [None] * 4


def test_only_ticker_and_day_datasets_take_symbols(lake):
    assert "security_id" in lake.load("securities").columns
    assert lake.load("trading_calendar").columns == [
        "trade_date",
        "open_at",
        "close_at",
        "early_close",
    ]
    with pytest.raises(ValueError, match="not keyed by ticker and day"):
        lake.load("securities", symbols=["META"])
    with pytest.raises(ValueError, match="no column"):
        lake.load("daily_bars", columns=["nope"])


def test_a_change_reported_again_is_one_change_dated_by_the_bars():
    from usequity.datasets.securities.build import Rename, settle_repeats

    d = date
    renames = [
        Rename("WE", "WEWKQ", d(2023, 11, 8)),
        Rename("WE", "WEWKQ", d(2023, 11, 16)),
        Rename("WE", "WEKWQ", d(2023, 11, 16)),
        Rename("CISSV", "CISS", d(2023, 6, 21)),
        Rename("CISSV", "CISS", d(2023, 6, 22)),
        Rename("BITE.WS", "ABVEW", d(2024, 7, 1)),
        Rename("BITE.WS", "ABVE.W", d(2024, 7, 1)),
    ]
    bars = {("CISSV", d(2023, 6, 21))}

    def traded(symbol, first, last):
        return any(s == symbol and first <= day <= last for s, day in bars)

    kept = settle_repeats(renames, traded)
    assert len(kept) == 4
    assert ("CISSV", "CISS", d(2023, 6, 22)) in [(r.old, r.new, r.day) for r in kept]
    assert [(r.old, r.new) for r in kept if r.old == "WE"] == [("WE", "WEWKQ")]
    assert {r.new for r in kept if r.old == "BITE.WS"} == {"ABVEW", "ABVE.W"}
    # Without bars, the first of a run stands.
    assert [r.day for r in settle_repeats(renames[3:5])] == [d(2023, 6, 21)]


def test_no_interval_ends_before_it_starts():
    from usequity.datasets.securities.build import Rename, Ticker, build

    tickers = [Ticker("WE", active=False, delisted=date(2023, 11, 8)), Ticker("WEWKQ")]
    renames = [Rename("WE", "WEWKQ", date(2023, 11, 8)), Rename("WE", "WEKWQ", date(2023, 11, 16))]
    _, history = build(tickers, renames)
    assert all(
        row["end_date"] is None or row["start_date"] is None or row["end_date"] >= row["start_date"]
        for row in history
    )


def test_a_share_class_figi_is_the_identifier_and_joins_its_tickers():
    old = Ticker(
        "HDI",
        "Harley-Davidson",
        "CS",
        active=False,
        delisted=date(2020, 1, 1),
        share_class_figi="BBG001S5N8V8",
    )
    new = Ticker("HOG", "Harley-Davidson", "CS", share_class_figi="BBG001S5N8V8")
    plain = Ticker("ZZZ", "No Figi Inc", "CS")
    securities, history = build([old, new, plain], [])
    assert sorted(row["security_id"] for row in securities) == ["BBG001S5N8V8", "US0000001"]
    assert {row["symbol"]: row["security_id"] for row in history} == {
        "HDI": "BBG001S5N8V8",
        "HOG": "BBG001S5N8V8",
        "ZZZ": "US0000001",
    }
    assert next(row for row in history if row["symbol"] == "HOG")["start_date"] == date(2020, 1, 2)


def test_a_share_class_figi_does_not_take_the_bars_of_the_tickers_earlier_holder():
    old = Ticker(
        "CHFC",
        "Chemical Financial",
        "CS",
        active=False,
        delisted=date(2019, 8, 1),
        share_class_figi="BBG001S5PRJ8",
    )
    new = Ticker("TCF", "TCF Financial", "CS", share_class_figi="BBG001S5PRJ8")
    securities, history = build([old, new], [], traded=lambda symbol, first, last: symbol == "TCF")
    assert len(securities) == 2
    spans = sorted(
        ((row["start_date"], row["security_id"]) for row in history if row["symbol"] == "TCF"),
        key=lambda item: _first(item[0]),
    )
    assert spans[0][1].startswith("US") and spans[0][0] is None
    assert spans[1] == (date(2019, 8, 2), "BBG001S5PRJ8")


def test_of_a_stock_and_its_rights_sharing_a_figi_only_the_stock_keeps_it():
    stock = Ticker(
        "COLA", "Columbus", "CS", share_class_figi="BBG025M79N15", figi_source="openfigi"
    )
    rights = Ticker(
        "COLAR", "Columbus Rights", "RIGHT", share_class_figi="BBG025M79N15", figi_source="openfigi"
    )
    _, history = build([stock, rights], [])
    ids = {row["symbol"]: row["security_id"] for row in history}
    assert ids["COLA"] == "BBG025M79N15" and ids["COLAR"].startswith("US")


def test_a_lake_identifier_is_not_reused_for_a_security_that_gains_a_figi():
    previous = [("ZZZ", FLOOR, None, "US0000007"), ("AAA", FLOOR, None, "US0000008")]
    securities, _ = build(
        [Ticker("ZZZ", "Z"), Ticker("AAA", "A", share_class_figi="BBG000000AAA")], [], previous
    )
    assert sorted(row["security_id"] for row in securities) == ["BBG000000AAA", "US0000007"]


def test_a_when_issued_line_keeps_its_own_identifier_and_dates():
    wi = Ticker(
        "NVRIw",
        "Enviri",
        "CS",
        active=False,
        delisted=date(2026, 6, 2),
        share_class_figi="BBG01YQ37BJ7",
    )
    regular = Ticker("NVRI", "Enviri Corporation", "CS", share_class_figi="BBG01YQ37BJ7")
    _, history = build([wi, regular], [Rename("HSC", "NVRI", date(2023, 6, 20))])
    rows = {row["symbol"]: row for row in history}
    assert rows["NVRI"]["start_date"] == date(2023, 6, 20)
    assert rows["NVRI"]["security_id"] == "BBG01YQ37BJ7"
    assert rows["NVRIw"]["security_id"].startswith("US")


def test_a_stated_start_stands_against_a_previous_end_days_later():
    old = Ticker(
        "OLDT",
        "Same Co",
        "CS",
        active=False,
        delisted=date(2020, 1, 10),
        share_class_figi="BBG000000XYZ",
    )
    new = Ticker("NEWT", "Same Co", "CS", share_class_figi="BBG000000XYZ")
    _, history = build([old, new], [Rename("OTHR", "NEWT", date(2020, 1, 6))])
    rows = {row["symbol"]: row for row in history}
    assert rows["NEWT"]["start_date"] == date(2020, 1, 6)
    assert rows["OLDT"]["end_date"] == date(2020, 1, 5)
    assert rows["OLDT"]["security_id"] == rows["NEWT"]["security_id"] == "BBG000000XYZ"


def test_the_new_ticker_starts_on_its_first_day_when_the_old_one_is_delisted_on_it():
    old = Ticker(
        "TMK",
        "Torchmark",
        "CS",
        active=False,
        delisted=date(2019, 8, 9),
        share_class_figi="BBG001S5WRX4",
    )
    new = Ticker("GL", "Globe Life", "CS", share_class_figi="BBG001S5WRX4")
    first = date(2019, 8, 9)
    _, history = build([old, new], [], traded=lambda symbol, a, b: symbol == "GL" and b >= first)
    rows = {row["symbol"]: row for row in history}
    assert rows["GL"]["start_date"] == first and rows["TMK"]["end_date"] == date(2019, 8, 8)


def test_the_first_day_counts_when_the_composite_figi_joins_the_tickers_too():
    figis = {"figi": "BBG0217D65Q3", "share_class_figi": "BBG0217D66S9"}
    old = Ticker(
        "RACC", "Research Alliance", "CS", active=False, delisted=date(2026, 12, 24), **figis
    )
    new = Ticker("OAKH", "Oak Hill Bio", "CS", **figis)
    first = date(2026, 12, 24)
    _, history = build([old, new], [], traded=lambda symbol, a, b: symbol == "OAKH" and b >= first)
    rows = {row["symbol"]: row for row in history}
    assert rows["OAKH"]["start_date"] == first and rows["RACC"]["end_date"] == date(2026, 12, 23)
    # Without a bar that day the new ticker still starts the day after.
    _, history = build([old, new], [], traded=lambda symbol, a, b: b >= date(2026, 12, 28))
    rows = {row["symbol"]: row for row in history}
    assert rows["OAKH"]["start_date"] == date(2026, 12, 25)


def test_a_retired_holder_keeps_its_ticker_until_its_delisting():
    gone = Ticker("ANSS", "Ansys Inc", "CS", active=False, delisted=date(2025, 7, 18))
    now = Ticker("ANSS", "Leverage Shares 1X Short Anthropic Daily ETF", "ETF")
    previous = [("ANSS", FLOOR, date(2025, 7, 18), "US0000042")]
    securities, history = build([now], [], previous, retired=[gone])
    spans = sorted(
        ((row["start_date"], row["end_date"], row["security_id"]) for row in history),
        key=lambda item: _first(item[0]),
    )
    assert spans[0] == (None, date(2025, 7, 18), "US0000042")
    assert spans[1][0] == date(2025, 7, 19) and spans[1][2] != "US0000042"
    assert {row["name"] for row in securities} == {gone.name, now.name}


def _bars(**spans):
    """``traded`` for tickers with a bar on the first and last day of each span."""

    def traded(symbol, first, last):
        return any(
            first <= date.fromisoformat(day) <= last
            for span in spans.get(symbol, ())
            for day in span
        )

    return traded


def _owners(history):
    """Each interval's holder, by ticker and start."""
    return {(row["symbol"], str(row["start_date"])): row["security_id"] for row in history}


def test_a_ticker_passed_on_again_does_not_give_its_new_holder_the_former_ones_history():
    # A shell became SHOT, left it for BNKK two years later, and another company listed as SHOT.
    now = Ticker("SHOT", "RMG ML Sports Holdings", "CS", cik="2")
    bonk = Ticker("BNKK", "Bonk, Inc.", "CS", cik="1", share_class_figi="BBG00VJHSMV0")
    old = Ticker("JUPW", "Jupiter Wellness, Inc.", "CS", cik="1", active=False)
    changes = [
        Rename("JUPW", "SHOT", date(2023, 9, 15)),
        Rename("SHOT", "BNKK", date(2025, 10, 10)),
    ]
    traded = _bars(
        JUPW=[("2020-10-30", "2023-09-14")],
        SHOT=[("2023-09-15", "2025-10-09"), ("2026-07-17", "2026-12-24")],
        BNKK=[("2025-10-10", "2026-12-24")],
    )
    securities, history = build([now, bonk, old], changes, traded=traded)
    owner = _owners(history)
    first = owner["JUPW", "None"]
    assert first == "BBG00VJHSMV0"
    assert owner["SHOT", "2023-09-15"] == owner["BNKK", "2025-10-10"] == first
    assert owner["SHOT", "2025-10-10"] != first
    assert {row["security_id"]: row["name"] for row in securities} == {
        first: "Bonk, Inc.",
        owner["SHOT", "2025-10-10"]: "RMG ML Sports Holdings",
    }


def test_a_ticker_held_for_weeks_and_given_back_joins_neither_history_to_the_next_holder():
    fund = Ticker("PIFI", "ClearShares Piton ETF", "ETF", share_class_figi="BBG00XNQGJK3")
    trust = Ticker("BTC", "Grayscale Bitcoin Mini Trust", "ETV", share_class_figi="BBG01NX636V7")
    changes = [Rename("PIFI", "BTC", date(2021, 4, 16)), Rename("BTC", "PIFI", date(2021, 5, 11))]
    _, history = build([fund, trust], changes)
    owner = _owners(history)
    assert owner["PIFI", "None"] == owner["BTC", "2021-04-16"] == "BBG00XNQGJK3"
    assert owner["PIFI", "2021-05-11"] == "BBG00XNQGJK3"
    assert owner["BTC", "2021-05-11"] == "BBG01NX636V7"


def test_a_change_ends_an_undated_inactive_record_that_stopped_trading():
    # The list keeps FMTO inactive with no date: it is the FMTO that became FMTOF.
    record = Ticker("FMTO", "Femto Technologies Inc.", "CS", active=False)
    before = Ticker("BCAN", "Femto", "CS", active=False, delisted=date(2025, 1, 28))
    changes = [
        Rename("BCAN", "FMTO", date(2025, 1, 28)),
        Rename("FMTO", "FMTOF", date(2025, 6, 23)),
    ]
    bars = {"BCAN": [("2022-05-31", "2025-01-27")], "FMTO": [("2025-01-28", "2025-06-20")]}
    securities, history = build([record, before], changes, traded=_bars(**bars))
    assert len(securities) == 1 and securities[0]["name"] == "Femto Technologies Inc."
    assert [(row[0], row[2]) for row in _history(history)] == [
        ("BCAN", date(2025, 1, 27)),
        ("FMTO", date(2025, 6, 22)),
        ("FMTOF", None),
    ]
    # Trading on under FMTO, the record is a later holder's.
    bars["FMTO"].append(("2026-01-05", "2026-02-05"))
    securities, history = build([record, before], changes, traded=_bars(**bars))
    owner = _owners(history)
    assert owner["BCAN", "None"] == owner["FMTO", "2025-01-28"] != owner["FMTO", "2025-06-23"]


def test_a_change_into_a_ticker_goes_to_the_holder_that_has_since_retired():
    gone = Ticker("SONN", "Sonnet BioTherapeutics", "CS", active=False, delisted=date(2025, 12, 3))
    now = Ticker("SONN", "Southern Company Corporate Units", "UNIT")
    change = Rename("BURG", "SONN", date(2020, 4, 2))
    securities, history = build([now], [change], retired=[gone])
    owner = _owners(history)
    assert owner["BURG", "None"] == owner["SONN", "2020-04-02"] != owner["SONN", "2025-12-04"]
    # A holder that left with the change itself did not take the ticker over.
    left = Ticker("SAFE", "Safehold Inc.", "CS", active=False, delisted=date(2023, 3, 31))
    after = Ticker("SAFE", "Safehold Inc. (new)", "CS")
    _, history = build([after], [Rename("STAR", "SAFE", date(2023, 3, 31))], retired=[left])
    owner = _owners(history)
    assert owner["STAR", "None"] == owner["SAFE", "2023-04-01"] != owner["SAFE", "None"]


def test_a_change_reported_months_early_waits_for_the_report_the_bars_agree_with():
    from usequity.datasets.securities.build import settle_repeats

    early, late = date(2025, 8, 27), date(2026, 6, 24)
    reports = [Rename("DEVS", "DEVSF", early), Rename("DEVS", "DEVSF", late)]
    on = _bars(DEVS=[("2024-11-07", "2025-10-01"), ("2026-01-05", "2026-06-23")])
    assert [change.day for change in settle_repeats(reports, on)] == [late]
    # The first report was right: the ticker stopped then, and the second repeats it years on.
    stopped = _bars(DEVS=[("2024-11-07", "2025-08-26")])
    assert [change.day for change in settle_repeats(reports, stopped)] == [early, late]
    # It went back to its former ticker in between: two changes.
    back = [*reports, Rename("DEVSF", "DEVS", date(2025, 12, 1))]
    assert len(settle_repeats(back, on)) == 3


def test_a_change_the_list_does_not_have_yet_keeps_the_old_tickers_history():
    day = date(2026, 12, 29)
    now = Ticker("HTCO", "High-Trend International Group", "CS", cik="1928948")
    stale = Ticker("HTI", "HALOZYME THERAPEUTICS INC", cik="1159036", active=False)
    changes = [Rename("CACO", "HTCO", date(2024, 9, 30)), Rename("HTCO", "HTI", day)]
    traded = _bars(CACO=[("2022-12-19", "2024-09-27")], HTCO=[("2024-09-30", "2026-12-28")])
    for listed in ([now, stale], [now]):
        securities, history = build(listed, changes, traded=traded, today=day)
        owner = _owners(history)
        assert owner["CACO", "None"] == owner["HTCO", "2024-09-30"] == owner["HTI", str(day)]
        held = {row["security_id"]: row for row in securities}[owner["HTI", str(day)]]
        assert (held["name"], held["symbol"], held["active"]) == (now.name, "HTI", True)
        assert ("HTCO", str(day)) not in owner
    # Weeks later a listed record of the old ticker is its next holder's.
    _, history = build([now], changes, traded=traded, today=date(2027, 2, 1))
    owner = _owners(history)
    assert owner["HTCO", "2024-09-30"] == owner["HTI", str(day)] != owner["HTCO", str(day)]


def test_a_stored_security_the_list_dropped_is_retired_but_one_it_still_has_is_not():
    known = pl.DataFrame(
        {
            "security_id": ["US0000001", "US0000002"],
            "symbol": ["HZN", "TCBIP"],
            "name": ["Horizon Global Corporation", "Texas Capital Bancshares, Inc. 6.5% Pfd"],
            "asset_type": ["CS", "PFD"],
            "exchange": [None, None],
            "cik": [None, "0001077428"],
            "figi": [None, None],
            "share_class_figi": [None, None],
            "figi_source": [None, None],
            "active": [False, False],
            "delist_date": [date(2023, 2, 9), date(2021, 6, 15)],
        },
        schema_overrides={
            c: pl.String for c in ("exchange", "figi", "share_class_figi", "figi_source")
        },
    )
    tickers = [
        Ticker("HZN", "Bright Horizon Energy Corporation", "CS", cik="0000000099"),
        Ticker("TCBIP", "Texas Capital Bancshares Inc", "PFD", cik="0001077428", active=False),
    ]
    (kept,) = retired_records(known, tickers)
    assert (kept.symbol, kept.name, kept.delisted) == (
        "HZN",
        "Horizon Global Corporation",
        date(2023, 2, 9),
    )
    moved = known.with_columns(
        pl.when(pl.col("symbol") == "HZN").then(pl.lit("0001637655")).otherwise("cik").alias("cik")
    )
    elsewhere = Ticker("HZNGQ", "Horizon Global Corp", "CS", cik="0001637655", active=False)
    assert retired_records(moved, [*tickers, elsewhere]) == []
    assert (kept.symbol, kept.name, kept.delisted) == (
        "HZN",
        "Horizon Global Corporation",
        date(2023, 2, 9),
    )


def test_a_reused_ticker_listed_with_its_last_holders_cik_does_not_replace_it():
    known = pl.DataFrame(
        {
            "symbol": ["IPXXU"],
            "name": ["Inflection Point Acquisition Corp. II Unit"],
            "asset_type": ["UNIT"],
            "exchange": ["XNAS"],
            "cik": ["0001970622"],
            "figi": ["BBG01G53MJG8"],
            "share_class_figi": ["BBG01G53MK93"],
            "figi_source": ["openfigi"],
            "active": [False],
            "delist_date": [date(2025, 3, 14)],
        }
    )
    new = Ticker(
        "IPXXU", "Inflection Point Mach X Bleichroeder Corp. Units", "UNIT", cik="0001970622"
    )
    (kept,) = retired_records(known, [new])
    assert (kept.share_class_figi, kept.delisted) == ("BBG01G53MK93", date(2025, 3, 14))
    # Listed again under its own name, or still listed as delisted, it is the same one.
    again = replace(new, name="Inflection Point Acquisition Corp. II Units")
    assert retired_records(known, [again]) == []
    assert retired_records(known, [replace(new, active=False)]) == []
