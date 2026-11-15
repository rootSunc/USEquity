"""trading_calendar: the derived rows fit the declared dataset and publish once."""

from __future__ import annotations

from datetime import date

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError
from equitylake_core.lake import Lake

from usequity import REGISTRY
from usequity.cli import update
from usequity.datasets import trading_calendar


@pytest.fixture
def lake(tmp_path):
    try:
        return Lake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))


def test_the_rows_reach_from_2016_to_the_end_of_next_year():
    frame = trading_calendar.derive(date(2026, 11, 15))
    assert frame.columns == list(trading_calendar.SPEC.columns)
    assert frame["date"].min() == date(2016, 1, 4)
    assert frame["date"].max() == date(2027, 12, 31)
    assert frame["date"].is_unique().all()
    assert frame.filter(pl.col("date").dt.year() == 2024).height == 252
    assert frame.filter(pl.col("early_close") & (pl.col("date").dt.year() == 2024))[
        "date"
    ].to_list() == [
        date(2024, 7, 3),
        date(2024, 11, 29),
        date(2024, 12, 24),
    ]


def test_an_update_publishes_the_calendar_once(lake):
    first = update(lake, date(2026, 11, 15))
    expected = trading_calendar.derive(date(2026, 11, 15)).height
    assert first.rows == {"trading_calendar": expected} and first.rejected == {}
    assert update(lake, date(2026, 11, 16)) is None
    assert lake.snapshot() == first.snapshot
    stored = lake.load("trading_calendar", start="2026-11-23", end="2026-11-30")
    assert stored.select("date", "early_close").rows() == [
        (date(2026, 11, 23), False),
        (date(2026, 11, 24), False),
        (date(2026, 11, 25), False),
        (date(2026, 11, 27), True),
        (date(2026, 11, 30), False),
    ]
    assert stored.schema["open_at"] == pl.Datetime("us", "UTC")


def test_a_new_year_extends_the_calendar(lake):
    update(lake, date(2026, 12, 31))
    later = update(lake, date(2027, 1, 4))
    assert later is not None
    assert lake.load("trading_calendar")["date"].max() == date(2028, 12, 29)
