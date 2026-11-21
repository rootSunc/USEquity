"""Security identity: building intervals from evidence, and reading by security."""

from __future__ import annotations

from datetime import date

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError

from usequity import REGISTRY, USLake
from usequity.datasets.securities import FLOOR, Rename, Ticker, build
from usequity.datasets.securities.source import (
    HISTORY_SCHEMA,
    SECURITIES_SCHEMA,
    rename,
    ticker,
)

RENAMED = date(2022, 6, 9)
META = Ticker("META", "Meta Platforms", "CS", "XNAS", "0001326801", "BBG000MM2P62")
FB_ETF = Ticker("FB", "A Buffer ETF", "ETF", "ARCX", figi="BBG01VRMNFB1")
TWTR = Ticker("TWTR", "Twitter", "CS", "XNYS", active=False, delisted=date(2022, 10, 31))


def _history(rows):
    return sorted(
        (row["symbol"], row["start_date"], row["end_date"], row["security_id"], row["basis"])
        for row in rows
    )


def test_a_renamed_security_keeps_its_id_and_a_reused_ticker_gets_another():
    securities, history = build([META, FB_ETF, TWTR], [Rename("FB", "META", RENAMED)])
    assert _history(history) == [
        ("FB", FLOOR, date(2022, 6, 8), "US0000001", "name_change"),
        ("FB", RENAMED, None, "US0000002", "directory"),
        ("META", RENAMED, None, "US0000001", "name_change"),
        ("TWTR", FLOOR, date(2022, 10, 31), "US0000003", "directory"),
    ]
    by_id = {row["security_id"]: row for row in securities}
    assert (by_id["US0000001"]["symbol"], by_id["US0000001"]["name"]) == ("META", "Meta Platforms")
    assert by_id["US0000002"]["type"] == "ETF" and by_id["US0000002"]["active"]
    assert by_id["US0000003"]["active"] is False
    assert by_id["US0000003"]["delisted"] == date(2022, 10, 31)


def test_a_delisting_beside_a_name_change_is_the_name_change():
    old = Ticker("OLD", "Old Name", "CS", active=False, delisted=date(2021, 3, 2))
    _, history = build(
        [old, Ticker("NEW", "New Name", "CS")], [Rename("OLD", "NEW", date(2021, 3, 1))]
    )
    assert _history(history) == [
        ("NEW", date(2021, 3, 1), None, "US0000001", "name_change"),
        ("OLD", FLOOR, date(2021, 2, 28), "US0000001", "directory"),
    ]


def test_a_chain_of_changes_is_one_security_even_through_a_ticker_no_list_knows():
    _, history = build(
        [Ticker("CCC", "Third Name", "CS")],
        [Rename("AAA", "BBB", date(2020, 5, 1)), Rename("BBB", "CCC", date(2021, 5, 1))],
    )
    assert _history(history) == [
        ("AAA", FLOOR, date(2020, 4, 30), "US0000001", "name_change"),
        ("BBB", date(2020, 5, 1), date(2021, 4, 30), "US0000001", "name_change"),
        ("CCC", date(2021, 5, 1), None, "US0000001", "name_change"),
    ]


def test_one_figi_on_a_delisted_and_a_listed_ticker_is_one_security():
    gone = Ticker("AAA", figi="F1", active=False, delisted=date(2018, 5, 1))
    securities, history = build([gone, Ticker("BBB", "Now", figi="F1")], [])
    assert _history(history) == [
        ("AAA", FLOOR, date(2018, 5, 1), "US0000001", "directory"),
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
    assert _history(history) == [("META", FLOOR, None, "US0000001", "directory")]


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
    assert now[("TWTR", FLOOR)] == ids["TWTR"]
    assert now[("FB", RENAMED)] == ids["FB"]
    # The FB of before the change is Meta's; the newcomer gets the next number.
    assert now[("FB", FLOOR)] == ids["META"]
    assert now[("ZZZ", FLOOR)] == "US0000004"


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
            "date": days * 3,
            # META before the change was another fund; FB after it is the buffer ETF.
            "symbol": ["FB"] * 4 + ["META"] * 4 + ["ZZZ"] * 4,
            "close": [190.0, 196.0, 30.0, 31.0, 12.0, 12.5, 184.0, 175.0, 5.0, 5.0, 5.0, 5.0],
        }
    )
    with lake.write("seed") as write:
        write.replace("securities", pl.DataFrame(securities, schema=SECURITIES_SCHEMA))
        write.replace("symbol_history", pl.DataFrame(history, schema=HISTORY_SCHEMA))
        write.put("daily_bars", bars)
        write.commit()
    return lake


def test_a_symbol_names_a_security_through_all_its_tickers(lake):
    meta = lake.load("daily_bars", symbols=["META"], columns=["date", "symbol", "close"])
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
    assert lake.load("trading_calendar").columns == ["date", "open_at", "close_at", "early_close"]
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
    assert all(row["end_date"] is None or row["end_date"] >= row["start_date"] for row in history)
