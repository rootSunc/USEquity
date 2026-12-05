"""Unadjusted daily bars of every listed stock and fund, keyed by the ticker of the day."""

from usequity.datasets.daily_bars.source import DIVERGENCE, fetch_day, fetch_range
from usequity.datasets.daily_bars.spec import SPEC
from usequity.roles import Use

ROLES = (
    Use(
        "primary",
        # Yahoo only for a watchlist, under today's tickers (see datasets/daily_bars/yahoo.py).
        ("alpaca", "yahoo"),
        gives="the bars, 2016 on, under the ticker each security traded as that day",
        without="no daily bars are fetched",
    ),
    Use(
        "verify",
        ("massive",),
        gives="which tickers traded each day, and a second opinion on every price",
        without=(
            "each day asks for the tickers of the last stored session (a new listing waits "
            "until the day is fetched again) and no price is checked against a second source"
        ),
        with_primary=("alpaca",),
    ),
)

__all__ = ["DIVERGENCE", "ROLES", "SPEC", "fetch_day", "fetch_range"]
