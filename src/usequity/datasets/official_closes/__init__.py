"""Official closes: the listing exchange's closing price, picked from the tape's closing prints."""

from usequity.datasets.official_closes.source import fetch_session, listing_on, select
from usequity.datasets.official_closes.spec import SPEC
from usequity.roles import Use

ROLES = (
    Use(
        "primary",
        ("alpaca",),
        gives="each session's official closes, from the closing prints of the consolidated tape",
        without="no official closes: reads fall back to daily_bars.close, Alpaca's last sale",
    ),
)

__all__ = ["ROLES", "SPEC", "fetch_session", "listing_on", "select"]
