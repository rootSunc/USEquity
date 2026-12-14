"""Yahoo Finance as a usequity plugin: an unofficial line, used only when a lake turns it on.

Nothing promises it keeps working, it publishes no limits, and its terms do
not cover building a database from it. A watchlist's bars and actions come
from its chart endpoint (:mod:`usequity_yahoo.chart`).
"""

from __future__ import annotations

from usequity.plugins import Plugin, WatchlistBars
from usequity.sources import Info
from usequity_yahoo.chart import NAME, YahooChart

INFO = Info(
    name=NAME,
    title="Yahoo Finance (unofficial)",
    url="https://finance.yahoo.com/",
    official=False,
    redistributable=False,
    credentials={},
    min_interval=0.5,
    limits="unpublished; 500 requests at two a second were all answered",
    headers=lambda values: {"User-Agent": "Mozilla/5.0"},
    opt_in=True,
)

PLUGIN = Plugin(
    vendor=INFO,
    roles={"daily_bars": ("primary",), "corporate_actions": ("primary",)},
    watchlist=WatchlistBars(
        source=lambda asks, end, actions: YahooChart(asks, end, actions=actions),
        absent="not on Yahoo (delisted, or not its ticker)",
    ),
)

__all__ = ["INFO", "NAME", "PLUGIN", "YahooChart"]
