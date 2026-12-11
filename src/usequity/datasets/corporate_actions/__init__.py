"""Splits, cash dividends and spin-offs, one row per event."""

from usequity.datasets.corporate_actions.source import (
    DIVIDEND_FLOOR,
    OVERLAP,
    fetch,
    merge,
    number,
    refile,
    tickers_on,
)
from usequity.datasets.corporate_actions.spec import SPEC
from usequity.roles import Use

ROLES = (
    Use(
        "primary",
        ("massive", "yahoo"),
        gives="splits since 1978 and cash dividends since 2016",
        without="corporate actions and adjustment factors are not refreshed",
    ),
    Use(
        "supplement",
        ("alpaca",),
        gives="spin-offs since 2016",
        without="a spin-off stays as the odd split Massive restates it as",
        with_primary=("massive",),
    ),
)

__all__ = [
    "DIVIDEND_FLOOR",
    "OVERLAP",
    "ROLES",
    "SPEC",
    "fetch",
    "merge",
    "number",
    "refile",
    "tickers_on",
]
