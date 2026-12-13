"""Replay a corporate-action window from shape-faithful fixtures.

Measured in the raw archive on 2026-12-02, keys and types only. Massive splits
and dividends: ``results[]`` plus ``next_url``, ``status``, ``request_id``.
A split row is ``ticker execution_date split_from split_to id`` (ratios were
ints). A dividend row adds ``cash_amount currency dividend_type frequency``
and, on most rows, ``declaration_date pay_date record_date``. Alpaca actions:
``corporate_actions.<type>s`` plus ``next_page_token``; a spin-off has the two
symbols, the two rates, ``ex_date``, ``id``, and the cusips and process date.
The fixture adds a forward split and a cash merger in the shape the
2026-12-09 fetch saw.
The numbers here are invented.

A first dividend fill was 906 pages on 2026-11-15 and 2,217 the next day, so
the source walks the pages and reports each one. A later day was 1 to 11.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import polars as pl
from equitylake_core.source import ReplayFetcher

from usequity.datasets.corporate_actions.alpaca import actions_request
from usequity.datasets.corporate_actions.massive import dividends_request, splits_request
from usequity.datasets.corporate_actions.source import ALPACA_FLOOR, DIVIDEND_FLOOR, fetch

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def _body(vendor: str, name: str) -> bytes:
    return (FIXTURES / vendor / name).read_bytes()


def test_a_window_replays_from_saved_pages_and_reports_each_one():
    end = date.today() + timedelta(days=90)
    spin = actions_request(ALPACA_FLOOR, end)
    splits = splits_request(None)
    dividends = dividends_request(DIVIDEND_FLOOR)
    replay = ReplayFetcher(
        {
            splits.key: [_body("massive", "splits_page.json")],
            f"{splits.key}#2": [_body("massive", "splits_page_2.json")],
            dividends.key: [_body("massive", "dividends_page.json")],
            spin.key: [_body("alpaca", "actions_page.json")],
        }
    )
    lines: list[str] = []
    found = fetch(replay, pl.DataFrame(), alpaca_actions=True, progress=lines.append)
    assert lines == [
        "Alpaca actions from 2016-01-01: 1 cash_merger, 1 spin_off, 1 split",
        "splits page 1: 1 rows, through 2020-08-31",
        "splits page 2: 1 rows, through 2020-01-01",
        "dividends page 1: 2 rows, through 2020-11-06",
    ]
    assert found.select(
        "ex_date",
        "symbol",
        "action_type",
        "split_to",
        "cash",
        "new_symbol",
        "source",
        "cross_check",
    ).rows() == [
        (date(2020, 8, 31), "AAA", "split", 4.0, None, None, "alpaca", "both"),
        (date(2020, 8, 31), "AAA", "split", 4.0, None, None, "massive", "both"),
        (date(2020, 11, 6), "AAA", "cash_dividend", None, 0.205, None, "massive", None),
        (date(2023, 1, 3), "GE", "spin_off", None, None, "GEHC", "alpaca", None),
        (date(2023, 6, 1), "BBB", "cash_merger", None, 11.5, None, "alpaca", None),
    ]
    assert replay.requests == {"alpaca": 1, "massive": 3}
