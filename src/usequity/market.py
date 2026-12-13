"""The US market as the core sees it: its datasets, and what derives the ones no source serves."""

from __future__ import annotations

from datetime import date

from equitylake_core.spec import Registry

from usequity.calendar import EASTERN
from usequity.datasets import (
    adj_factors,
    corporate_actions,
    cover_pages,
    daily_bars,
    filings,
    financial_facts,
    fundamentals,
    issuers,
    official_closes,
    returns,
    securities,
    security_events,
    shares_outstanding,
    trading_calendar,
)
from usequity.roles import Use
from usequity.sources import Info, alpaca, massive, openfigi, sec, yahoo

REGISTRY = Registry(
    [
        trading_calendar.SPEC,
        securities.SECURITIES,
        securities.ATTRIBUTES,
        securities.ALIASES,
        security_events.SPEC,
        corporate_actions.SPEC,
        adj_factors.SPEC,
        daily_bars.SPEC,
        returns.SPEC,
        official_closes.SPEC,
        issuers.SPEC,
        filings.SPEC,
        financial_facts.SPEC,
        fundamentals.SPEC,
        cover_pages.SPEC,
        shares_outstanding.SPEC,
    ],
    zone=EASTERN,
)

#: Every vendor this package can ask, by name.
VENDORS: dict[str, Info] = {
    info.name: info for info in (alpaca.INFO, massive.INFO, openfigi.INFO, sec.INFO, yahoo.INFO)
}

#: The roles of every fetched dataset. Identity is one fetch for two datasets,
#: declared under ``securities``.
ROLES: dict[str, tuple[Use, ...]] = {
    securities.SECURITIES.name: securities.ROLES,
    daily_bars.SPEC.name: daily_bars.ROLES,
    official_closes.SPEC.name: official_closes.ROLES,
    corporate_actions.SPEC.name: corporate_actions.ROLES,
    filings.SPEC.name: filings.ROLES,
    financial_facts.SPEC.name: financial_facts.ROLES,
    cover_pages.SPEC.name: cover_pages.ROLES,
}


class LakeCalendar:
    """The sessions the lake's own ``trading_calendar`` holds, for the core's planner."""

    def __init__(self, lake):
        self.lake = lake
        self._days: list[date] | None = None

    def sessions(self, start: date, end: date) -> list[date]:
        if self._days is None:
            from equitylake_core.lake import Lake

            self._days = sorted(
                Lake.load(self.lake, "trading_calendar", columns=["trade_date"])["trade_date"]
            )
        return [day for day in self._days if start <= day <= end]
