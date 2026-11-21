"""The US market as the core sees it: its datasets, and what derives the ones no source serves."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date

import polars as pl
from equitylake_core.spec import Registry

from usequity.datasets import (
    adj_factors,
    corporate_actions,
    daily_bars,
    securities,
    trading_calendar,
)
from usequity.roles import Use
from usequity.sources import Info, alpaca, massive

REGISTRY = Registry(
    [
        trading_calendar.SPEC,
        securities.SECURITIES,
        securities.HISTORY,
        corporate_actions.SPEC,
        adj_factors.SPEC,
        daily_bars.SPEC,
    ]
)

#: Datasets computed rather than fetched: name to a function of today's date
#: that returns every row the dataset should hold.
DERIVED: dict[str, Callable[[date], pl.DataFrame]] = {
    trading_calendar.SPEC.name: trading_calendar.derive,
}

#: Every vendor this package can ask, by name.
VENDORS: dict[str, Info] = {info.name: info for info in (alpaca.INFO, massive.INFO)}

#: The roles of every fetched dataset. Identity is one fetch for two datasets,
#: declared under ``securities``.
ROLES: dict[str, tuple[Use, ...]] = {
    securities.SECURITIES.name: securities.ROLES,
    daily_bars.SPEC.name: daily_bars.ROLES,
    corporate_actions.SPEC.name: corporate_actions.ROLES,
}
