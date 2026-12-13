"""trading_calendar: the derived rows fit the declared dataset and publish once."""

from __future__ import annotations

from datetime import UTC, date, datetime

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError
from equitylake_core.lake import Lake

from usequity import REGISTRY
from usequity.datasets import trading_calendar
from usequity.steps.calendar import derive
from usequity.steps.run import update


@pytest.fixture
def lake(tmp_path):
    try:
        return Lake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))


def test_the_rows_reach_from_2016_to_the_end_of_next_year():
    frame = derive(date(2026, 11, 15))
    assert frame.columns == list(trading_calendar.SPEC.columns)
    assert frame["trade_date"].min() == date(2016, 1, 4)
    assert frame["trade_date"].max() == date(2027, 12, 31)
    assert frame["trade_date"].is_unique().all()
    assert frame.filter(pl.col("trade_date").dt.year() == 2024).height == 252
    assert frame.filter(pl.col("early_close") & (pl.col("trade_date").dt.year() == 2024))[
        "trade_date"
    ].to_list() == [
        date(2024, 7, 3),
        date(2024, 11, 29),
        date(2024, 12, 24),
    ]


def _at(year, month, day):
    return datetime(year, month, day, 12, 0, tzinfo=UTC)


def test_an_update_publishes_the_calendar_once(lake):
    first = update(lake, now=_at(2026, 11, 15)).commits
    expected = derive(date(2026, 11, 15)).height
    assert [commit.rows for commit in first] == [{"trading_calendar": expected}]
    assert update(lake, now=_at(2026, 11, 16)).commits == []
    assert lake.snapshot() == first[0].snapshot
    stored = lake.load("trading_calendar", start="2026-11-23", end="2026-11-30")
    assert stored.select("trade_date", "early_close").rows() == [
        (date(2026, 11, 23), False),
        (date(2026, 11, 24), False),
        (date(2026, 11, 25), False),
        (date(2026, 11, 27), True),
        (date(2026, 11, 30), False),
    ]
    assert stored.schema["open_at"] == pl.Datetime("us", "UTC")


def test_a_new_year_extends_the_calendar(lake):
    update(lake, now=_at(2026, 12, 31))
    assert len(update(lake, now=_at(2027, 1, 4)).commits) == 1
    assert lake.load("trading_calendar")["trade_date"].max() == date(2028, 12, 29)
