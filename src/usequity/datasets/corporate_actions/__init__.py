"""Corporate actions, one row per event and source."""

from usequity.datasets.corporate_actions.source import (
    ALPACA_FLOOR,
    DIVIDEND_FLOOR,
    OVERLAP,
    checks,
    dividend_kind,
    dividends_on,
    fetch,
    merge,
    number,
    reconcile,
    refile,
    share_action,
    tickers_on,
)
from usequity.datasets.corporate_actions.spec import ACTIONS, MERGERS, SHARE_ACTIONS, SPEC
from usequity.roles import Use

ROLES = (
    Use(
        "primary",
        ("massive",),
        gives="splits since 1978 and cash dividends since 2016",
        without="corporate actions and adjustment factors are not refreshed",
    ),
    Use(
        "supplement",
        ("alpaca",),
        gives="spin-offs, mergers, rights and worthless removals, and a check on splits, since 2016",
        without=(
            "no spin-offs, mergers, rights or split checks; a spin-off stays as the odd split "
            "Massive restates it as"
        ),
        with_primary=("massive",),
    ),
)

__all__ = [
    "ACTIONS",
    "ALPACA_FLOOR",
    "DIVIDEND_FLOOR",
    "MERGERS",
    "OVERLAP",
    "ROLES",
    "SHARE_ACTIONS",
    "SPEC",
    "checks",
    "dividend_kind",
    "dividends_on",
    "fetch",
    "merge",
    "number",
    "reconcile",
    "refile",
    "share_action",
    "tickers_on",
]
