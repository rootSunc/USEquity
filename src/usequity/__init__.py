"""USEquity: the US market package of EquityLake Core."""

from __future__ import annotations

from equitylake_core import hooks

from usequity.market import REGISTRY
from usequity.query.lake import DEFAULT_ROOT, ROOT_ENV, USLake, lake_root, open_lake

__version__ = "1.0.0"

# Name the command a write refusal points to, before any lake is opened.
hooks.install(upgrade_command=lambda: "`useq upgrade --apply`")

#: Realtime quotes (:mod:`usequity.realtime`), imported on first use. A whole board is
#: ``usequity.realtime.market``: ``usequity.market`` is the market registry's module.
_REALTIME = frozenset({"quote", "quote_with_receipt", "watch", "intraday", "intraday_with_receipt"})


def bars(
    symbols,
    *,
    start=None,
    end=None,
    adjust: str | None = None,
    include_now: bool = False,
    root=None,
    lake: bool | None = None,
    fetch=None,
):
    """Daily bars of *symbols*.

    With a lake, the stored bars, and with *include_now* the live session too
    (see :mod:`usequity.realtime.bars`). With no lake, Yahoo's chart for today's
    ticker: unofficial, no delisted history. ``lake=False`` skips the lake even
    if one exists.
    """
    from usequity.query.ondemand import bars as yahoo_bars
    from usequity.query.ondemand import lake_ready

    use_lake = lake_ready(None if root in (None, False) else root) if lake is None else lake
    if use_lake:
        from usequity.realtime.api import bars as lake_bars

        return lake_bars(
            symbols,
            start=start,
            end=end,
            adjust=adjust,
            include_now=include_now,
            root=root,
        )
    if include_now:
        raise ValueError("include_now needs a lake (`useq init`)")
    options = {} if fetch is None else {"fetch": fetch}
    return yahoo_bars(
        symbols, start=start, end=end, adjust=adjust, root=root, lake=False, **options
    )


load_bars = bars


def __getattr__(name: str):
    if name == "realtime":
        import importlib

        return importlib.import_module("usequity.realtime")
    if name in _REALTIME:
        from usequity.realtime import api

        return getattr(api, name)
    raise AttributeError(f"module 'usequity' has no attribute {name!r}")


__all__ = [
    "DEFAULT_ROOT",
    "REGISTRY",
    "ROOT_ENV",
    "USLake",
    "__version__",
    "bars",
    "intraday",
    "intraday_with_receipt",
    "lake_root",
    "load_bars",
    "open_lake",
    "quote",
    "quote_with_receipt",
    "watch",
]
