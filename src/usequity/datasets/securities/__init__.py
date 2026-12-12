"""Security identity: what each security is, and which ticker meant it when."""

from usequity.datasets.securities.build import FLOOR, Rename, Ticker, build, listing_start
from usequity.datasets.securities.source import fetch, first_bars, traded_in
from usequity.datasets.securities.spec import ALIASES, ATTRIBUTES, SECURITIES
from usequity.roles import Use

#: ``securities`` and ``security_attributes`` are built together from the same answers.
ROLES = (
    Use(
        "primary",
        ("massive",),
        gives="every ticker, listed or delisted, with its current or last holder",
        without="security identity is not rebuilt",
    ),
    Use(
        "supplement",
        ("alpaca",),
        gives="name changes, which join a security's old and new tickers",
        without="tickers are joined only where their FIGIs agree, so most renames are missed",
        with_primary=("massive",),
    ),
    Use(
        "supplement",
        ("openfigi",),
        gives="share-class FIGIs the reference list leaves out (mostly delisted securities), "
        "so more securities get an identifier that is the same in every lake",
        without="a security without a FIGI from the reference list is called by a hash of "
        "its first ticker and start, which changes if the sources later fill in its history",
        with_primary=("massive",),
    ),
)

__all__ = [
    "ALIASES",
    "ATTRIBUTES",
    "FLOOR",
    "ROLES",
    "SECURITIES",
    "Rename",
    "Ticker",
    "build",
    "fetch",
    "first_bars",
    "listing_start",
    "traded_in",
]
