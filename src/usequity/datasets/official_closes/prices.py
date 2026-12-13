"""The closing prices used to derive adjustment factors."""

from __future__ import annotations

import polars as pl
from equitylake_core.lake import Lake

from usequity.datasets.adj_factors import needed_sessions


def closes(
    lake: Lake, actions: pl.DataFrame | None = None, history: pl.DataFrame | None = None
) -> pl.DataFrame:
    """Every stored session's close for pricing dividends: ``symbol``, ``trade_date``, ``close``.

    A bar's ``close`` is already the official close where one is known
    (:mod:`usequity.datasets.daily_bars.closes`). Given the *actions* to derive
    factors from (and ``security_attributes``), only the sessions that derivation
    reads (:func:`adj_factors.needed_sessions`); the factors come out the same,
    and the whole price history (27 million rows in 2026) is never held at once.
    """
    if actions is None:
        return Lake.load(lake, "daily_bars", columns=["symbol", "trade_date", "close"])
    priced = Lake.load(lake, "daily_bars", columns=["symbol", "trade_date"], where=_HAS_CLOSE)
    wanted = needed_sessions(actions, priced, history)
    del priced
    keys = wanted.select(_KEY.alias("_key"))["_key"]
    return Lake.load(
        lake,
        "daily_bars",
        columns=["symbol", "trade_date", "close"],
        where=_KEY.is_in(keys.implode()),
    )


_HAS_CLOSE = pl.col("close").is_not_null()
#: One string per ticker and day, to pick rows by while they are read.
_KEY = pl.concat_str([pl.col("symbol"), pl.col("trade_date").cast(pl.String)], separator="|")
