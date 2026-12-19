"""The official close picked from the tape's closing prints, case by case as measured."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import polars as pl

from usequity.datasets.official_closes import select
from usequity.datasets.official_closes.alpaca import PRINTS_SCHEMA

DAY = date(2026, 11, 13)
CLOSE = datetime(2026, 11, 13, 21, 0, tzinfo=UTC)


def prints(*rows):
    return pl.DataFrame(
        [
            {
                "symbol": s,
                "at": CLOSE + timedelta(seconds=t),
                "price": p,
                "size": z,
                "venue": v,
                "conditions": c.split(","),
            }
            for s, t, p, z, v, c in rows
        ],
        schema=PRINTS_SCHEMA,
    )


def picked(found):
    return {
        row["symbol"]: (row["price"], row["basis"], row["venue"])
        for row in found.iter_rows(named=True)
    }


def test_the_listing_venues_official_close_wins():
    found = select(
        prints(
            ("SPY", 0.1, 754.37, 1_500_000, "P", "6"),
            ("SPY", 0.3, 754.35, 30_000, "Q", "6,X"),
            ("SPY", 0.2, 754.37, 100, "P", "M"),
            ("SPY", 0.2, 754.36, 100, "Q", "M"),
        ),
        {"SPY": "ARCX"},
        DAY,
    )
    assert picked(found) == {"SPY": (754.37, "official_close", "P")}


def test_an_odd_lot_cross_is_still_the_official_close():
    # OPENL: the last round lot was 0.0136, Nasdaq crossed 19 shares at 0.0147.
    found = select(
        prints(
            ("OPENL", 0.1, 0.0136, 100, "P", "M"),
            ("OPENL", 0.6, 0.0147, 19, "Q", "6,I"),
            ("OPENL", 0.6, 0.0147, 19, "Q", "M"),
        ),
        {"OPENL": "XNAS"},
        DAY,
    )
    assert picked(found) == {"OPENL": (0.0147, "official_close", "Q")}


def test_before_official_close_prints_the_listing_auction_is_the_largest_cross():
    # GE on 2019-03-21: Nasdaq crossed 540 shares first, NYSE 2,547,495 forty seconds later.
    found = select(
        prints(("GE", 0.3, 10.27, 540, "T", "6,X"), ("GE", 40.9, 10.27, 2_547_495, "N", "6")),
        {"GE": "XNYS"},
        DAY,
    )
    assert picked(found)["GE"] == (10.27, "closing_auction", "N")


def test_a_security_that_moved_exchange_is_judged_by_its_cross_not_todays_listing():
    # EGHT was on NYSE in 2019 and is on Nasdaq now.
    found = select(
        prints(("EGHT", 0.4, 20.83, 800, "T", "6,X"), ("EGHT", 61.0, 20.86, 400_000, "N", "6")),
        {"EGHT": "XNAS"},
        DAY,
    )
    assert picked(found)["EGHT"] == (20.86, "closing_auction", "N")


def test_without_an_auction_the_listing_venues_official_close_and_no_other():
    found = select(
        prints(
            ("RSPS", 0.1, 32.59, 100, "P", "M"),
            ("RSPS", 0.2, 32.585, 100, "T", "M"),
            ("LONE", 0.1, 5.0, 100, "T", "M"),
        ),
        {"RSPS": "ARCX", "LONE": "XNYS"},
        DAY,
    )
    assert picked(found) == {"RSPS": (32.59, "official_close", "P")}


def test_a_session_replays_from_saved_pages_and_archives_only_when_asked():
    """Two pages, in the multi-symbol trades shape from Alpaca's API description.

    The numbers are invented; this is not a copy of an archived session. A trade whose conditions are only tape and a blank
    is not a closing print.
    """
    from pathlib import Path

    from equitylake_core.source import ReplayFetcher

    from usequity.datasets.official_closes import fetch_session
    from usequity.datasets.official_closes.alpaca import ClosingPrints
    from usequity.datasets.official_closes.source import WINDOW

    fixtures = Path(__file__).resolve().parents[1] / "fixtures" / "alpaca"
    gaps = pl.DataFrame({"period": [DAY.isoformat()] * 2, "entity": ["BBB", "AAA"]})
    source = ClosingPrints(CLOSE, CLOSE + WINDOW)
    planned = source.plan(gaps)
    assert len(planned) == 1 and planned[0].archive is False
    kept = ClosingPrints(CLOSE, CLOSE + WINDOW, archive=True).plan(gaps)
    assert [request.archive for request in kept] == [True]
    replay = ReplayFetcher(
        {
            planned[0].key: [(fixtures / "trades_page.json").read_bytes()],
            f"{planned[0].key}#2": [(fixtures / "trades_page_2.json").read_bytes()],
        }
    )
    found = fetch_session(replay, DAY, CLOSE, ["BBB", "AAA"], {"AAA": "XNYS", "BBB": "XNAS"})
    assert picked(found) == {
        "AAA": (10.75, "closing_auction", "N"),
        "BBB": (20.0, "official_close", "Q"),
    }
    assert replay.requests == {"alpaca": 2}
