"""The OpenBB provider object."""

from __future__ import annotations

from openbb_core.provider.abstract.provider import Provider

from openbb_usequity.models.equity_historical import UsequityEquityHistoricalFetcher

usequity_provider = Provider(
    name="usequity",
    description="Daily bars from a local USEquity lake.",
    website="https://github.com/rootSunc/USEquity",
    fetcher_dict={"UsequityEquityHistorical": UsequityEquityHistoricalFetcher},
)

__all__ = ["usequity_provider"]
