"""Sources another package adds: what a plugin declares, and finding the installed ones.

A plugin is a distribution that names a :class:`Plugin` under the entry point
group ``usequity.plugins``::

    [project.entry-points."usequity.plugins"]
    yahoo = "usequity_yahoo:PLUGIN"

It brings one vendor (its :class:`~usequity.sources.Info`), says which roles
of which datasets the vendor can fill (it is tried after the built-in
candidates), and, for a vendor that serves a watchlist's daily bars, how to
ask for them (:class:`WatchlistBars`). The update step, the source switch
and the checks around them stay in this package.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date
from functools import cache
from importlib.metadata import entry_points

import polars as pl
from equitylake_core.source import Source

from usequity.sources import Info

GROUP = "usequity.plugins"

#: The columns of a watchlist bar, as a :class:`WatchlistBars` source answers them.
BARS_SCHEMA = {
    "trade_date": pl.Date,
    "symbol": pl.String,
    "open": pl.Float64,
    "high": pl.Float64,
    "low": pl.Float64,
    "close": pl.Float64,
    "volume": pl.Float64,
    "vwap": pl.Float64,
    "trades": pl.Int64,
    "flags": pl.List(pl.String),
}


@dataclass(frozen=True)
class WatchlistBars:
    """How a vendor serves the daily bars of a watchlist, one ticker at a time.

    ``source(asks, end, actions)`` is a core ``Source`` for ``gather``: *asks*
    maps a ticker to the first day wanted, *end* is the last. It plans one
    request per ticker with the cell ``(end, ticker)`` and parses each answer
    into one frame: rows with ``trade_date`` are bars (:data:`BARS_SCHEMA`);
    with *actions*, rows with ``ex_date`` are ``corporate_actions`` rows
    (without ``seq``). A bar flagged ``spin_off_guessed`` makes the next run
    ask for that ticker's whole history again.
    """

    source: Callable[[Mapping[str, date], date, bool], Source]
    #: Why a ticker answered 404, as the update reports it.
    absent: str = "not served (delisted, or not its ticker)"


@dataclass(frozen=True)
class Plugin:
    """One vendor another package adds."""

    vendor: Info
    #: Dataset to the roles (``primary``, ``verify``, ``supplement``) the vendor can fill.
    roles: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    #: Set when the vendor fills a watchlist's ``daily_bars``.
    watchlist: WatchlistBars | None = None


class PluginError(RuntimeError):
    """An installed plugin cannot be loaded or does not fit this package."""


@cache
def installed() -> dict[str, Plugin]:
    """The installed plugins, by vendor name."""
    found: dict[str, Plugin] = {}
    for point in sorted(entry_points(group=GROUP), key=lambda point: point.name):
        try:
            plugin = point.load()
        except Exception as exc:  # a broken plugin is named, not a bare traceback
            raise PluginError(f"plugin {point.name} ({point.value}) did not load: {exc}") from exc
        if not isinstance(plugin, Plugin):
            raise PluginError(f"plugin {point.name} ({point.value}) is not a usequity Plugin")
        name = plugin.vendor.name
        if name in found:
            raise PluginError(f"two plugins add the vendor {name}")
        found[name] = plugin
    return found


def watchlist_vendor(name: str | None) -> WatchlistBars | None:
    """The watchlist bars of vendor *name*, when an installed plugin adds them."""
    plugin = installed().get(name) if name is not None else None
    return plugin.watchlist if plugin is not None else None


def split_answer(frame: pl.DataFrame) -> tuple[pl.DataFrame, pl.DataFrame]:
    """The bars and the corporate actions in one :class:`WatchlistBars` answer."""
    if frame.is_empty() or "trade_date" not in frame.columns:
        bars = pl.DataFrame(schema=BARS_SCHEMA)
    else:
        bars = frame.filter(pl.col("trade_date").is_not_null()).select(list(BARS_SCHEMA))
    if frame.is_empty() or "ex_date" not in frame.columns:
        actions = pl.DataFrame()
    else:
        keep = [
            column for column in frame.columns if column == "symbol" or column not in BARS_SCHEMA
        ]
        actions = frame.filter(pl.col("ex_date").is_not_null()).select(keep)
    return bars, actions
