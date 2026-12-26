"""The US market as the core sees it: its datasets, and what derives the ones no source serves."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

from equitylake_core.spec import Registry

from usequity.calendar import EASTERN
from usequity.datasets import (
    adj_factors,
    corporate_actions,
    cover_pages,
    daily_bars,
    earnings_announcements,
    fails_to_deliver,
    filing_events,
    filings,
    financial_facts,
    fundamentals,
    industry_classification,
    insider_footnotes,
    insider_owners,
    insider_transactions,
    institutional_holdings,
    institutional_reports,
    issuers,
    macro_indicators,
    market_breadth,
    official_closes,
    otc_settlements,
    returns,
    securities,
    security_cusips,
    security_events,
    shares_outstanding,
    short_interest,
    short_volume,
    trading_calendar,
    treasury_rates,
    valuation_metrics,
)
from usequity.plugins import PluginError, installed
from usequity.roles import Use
from usequity.sources import Info, alpaca, finra, fred, massive, openfigi, sec, treasury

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
        market_breadth.SPEC,
        valuation_metrics.SPEC,
        official_closes.SPEC,
        otc_settlements.SPEC,
        issuers.SPEC,
        industry_classification.SPEC,
        filings.SPEC,
        filing_events.SPEC,
        earnings_announcements.SPEC,
        financial_facts.SPEC,
        fundamentals.SPEC,
        cover_pages.SPEC,
        shares_outstanding.SPEC,
        insider_transactions.SPEC,
        insider_owners.SPEC,
        insider_footnotes.SPEC,
        institutional_holdings.SPEC,
        institutional_reports.SPEC,
        fails_to_deliver.SPEC,
        security_cusips.SPEC,
        short_volume.SPEC,
        short_interest.SPEC,
        treasury_rates.SPEC,
        macro_indicators.SPEC,
    ],
    zone=EASTERN,
)

#: Every vendor this package can ask without a plugin, by name.
BUILT_IN_VENDORS: dict[str, Info] = {
    info.name: info
    for info in (
        alpaca.INFO,
        massive.INFO,
        openfigi.INFO,
        sec.INFO,
        treasury.INFO,
        fred.INFO,
        finra.INFO,
    )
}

#: The roles of every fetched dataset, before plugins add candidates. Identity
#: is one fetch for two datasets, declared under ``securities``.
BUILT_IN_ROLES: dict[str, tuple[Use, ...]] = {
    securities.SECURITIES.name: securities.ROLES,
    daily_bars.SPEC.name: daily_bars.ROLES,
    otc_settlements.SPEC.name: otc_settlements.ROLES,
    official_closes.SPEC.name: official_closes.ROLES,
    corporate_actions.SPEC.name: corporate_actions.ROLES,
    filings.SPEC.name: filings.ROLES,
    financial_facts.SPEC.name: financial_facts.ROLES,
    cover_pages.SPEC.name: cover_pages.ROLES,
    insider_transactions.SPEC.name: insider_transactions.ROLES,
    institutional_holdings.SPEC.name: institutional_holdings.ROLES,
    fails_to_deliver.SPEC.name: fails_to_deliver.ROLES,
    short_volume.SPEC.name: short_volume.ROLES,
    short_interest.SPEC.name: short_interest.ROLES,
    treasury_rates.SPEC.name: treasury_rates.ROLES,
    macro_indicators.SPEC.name: macro_indicators.ROLES,
}


def vendors() -> dict[str, Info]:
    """Every vendor this install can ask: the built-in ones, then the plugins'."""
    found = dict(BUILT_IN_VENDORS)
    for name, plugin in installed().items():
        if name in found:
            raise PluginError(f"a plugin adds the vendor {name}, which is built in")
        found[name] = plugin.vendor
    return found


def roles() -> dict[str, tuple[Use, ...]]:
    """The roles of every fetched dataset, each plugin's vendor tried after the built-in ones."""
    merged = dict(BUILT_IN_ROLES)
    for name, plugin in installed().items():
        for dataset, wanted in plugin.roles.items():
            uses = merged.get(dataset)
            if uses is None:
                raise PluginError(f"plugin {name}: {dataset} is not a dataset with sources")
            unknown = sorted(set(wanted) - {use.role for use in uses})
            if unknown:
                raise PluginError(f"plugin {name}: {dataset} has no role {', '.join(unknown)}")
            merged[dataset] = tuple(
                replace(use, candidates=(*use.candidates, name)) if use.role in wanted else use
                for use in uses
            )
    return merged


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
