"""Replay daily-bar parses from shape-faithful fixtures, not from archived vendor bytes.

Alpaca and Massive are not redistributable, so these files are written
to the field shape measured in the lake's raw archive on 2026-12-02 (Alpaca:
``bars`` plus ``next_page_token``, a bar's keys ``t o h l c v vw n``, ``v`` an
int; Massive grouped: ``results[]`` of ``T o h l c v vw n t``, prices sometimes
ints). The numbers are invented. A zero-volume Massive row is included because
that is the shape that must not count as a trade.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from equitylake_core.source import ReplayFetcher

from usequity.datasets.daily_bars import DIVERGENCE, fetch_day
from usequity.datasets.daily_bars.alpaca import parse_bars
from usequity.datasets.daily_bars.massive import parse_grouped

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
DAY = date(2026, 11, 13)


def _body(vendor: str, name: str) -> bytes:
    return (FIXTURES / vendor / name).read_bytes()


def test_a_saved_bars_page_parses_to_one_row_per_symbol():
    frame = parse_bars(_body("alpaca", "daily_bars_page.json"))
    assert frame.select("trade_date", "symbol", "close", "volume", "trades").rows() == [
        (DAY, "AAA", 11.0, 100.0, 7)
    ]


def test_a_saved_grouped_day_drops_the_row_with_no_trades():
    frame = parse_grouped(_body("massive", "grouped_day.json"))
    assert frame.select("symbol", "close").rows() == [("AAA", 11.0), ("BBB", 11.0)]


def test_a_session_replays_from_saved_pages_and_flags_the_disagreement():
    replay = ReplayFetcher(
        {
            f"grouped/{DAY}": [_body("massive", "grouped_day.json")],
            f"bars/{DAY}/{DAY}/0": [_body("alpaca", "daily_bars_page.json")],
            f"bars/{DAY}/{DAY}/0#2": [_body("alpaca", "daily_bars_page_2.json")],
        }
    )
    found = fetch_day(replay, DAY, [], stored=set(), verify=True, retry=None)
    assert found.notes == []
    assert found.expected == {"AAA", "BBB"}
    assert found.bars.select("trade_date", "symbol", "close", "source", "flags").rows() == [
        (DAY, "AAA", 11.0, "alpaca", []),
        (DAY, "BBB", 11.25, "alpaca", [DIVERGENCE]),
    ]
    assert replay.requests == {"massive": 1, "alpaca": 2}
