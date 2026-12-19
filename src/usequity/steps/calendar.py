"""Derive the trading calendar: ask which sessions exist, then store the rows."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date

import polars as pl
from equitylake_core.lake import Commit, Lake

from usequity.calendar import FIRST_DAY, sessions
from usequity.datasets.trading_calendar import rows
from usequity.datasets.trading_calendar.spec import SPEC


def derive(today: date) -> pl.DataFrame:
    """Every session from 1994 through the end of the year after *today*."""
    return rows(sessions(FIRST_DAY, date(today.year + 1, 12, 31)))


#: Datasets computed rather than fetched: name to a function of today's date.
DERIVED: dict[str, Callable[[date], pl.DataFrame]] = {SPEC.name: derive}


def commit(lake: Lake, day: date) -> Commit | None:
    """Replace every derived dataset and commit them together."""
    with lake.write(f"derive-{day:%Y%m%d}") as write:
        for dataset, make in DERIVED.items():
            write.replace(dataset, make(day))
        return write.commit(message=f"derive {day}")
