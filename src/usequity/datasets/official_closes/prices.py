"""The closing prices used to derive adjustment factors."""

from __future__ import annotations

import polars as pl
from equitylake_core.lake import Lake

from usequity.datasets.adj_factors import needed_sessions


def closes(
    lake: Lake, actions: pl.DataFrame | None = None, history: pl.DataFrame | None = None
) -> pl.DataFrame:
    """Every stored session's close for pricing dividends: the official close where known.

    ``symbol``, ``date``, ``close``. Alpaca's own close is the last sale, which for
    a thinly traded name, or a fund before mid-2022, is not the official close.

    Given the *actions* to derive factors from (and ``symbol_history``), only
    the sessions that derivation reads (:func:`adj_factors.needed_sessions`);
    the factors come out the same, and the whole price history (27 million
    rows in 2026) is never held at once.
    """
    if actions is None:
        bars = Lake.load(lake, "daily_bars", columns=["symbol", "date", "close"])
        official = Lake.load(lake, "official_closes", columns=["symbol", "date", "price"])
        return closing_prices(bars, official)
    priced = Lake.load(lake, "daily_bars", columns=["symbol", "date"], where=_HAS_CLOSE)
    # A bar without a close still has a price when its official close is known.
    unpriced = Lake.load(lake, "daily_bars", columns=["symbol", "date"], where=~_HAS_CLOSE)
    if unpriced.height:
        rescued = Lake.load(
            lake, "official_closes", columns=["symbol", "date"], where=pl.col("price").is_not_null()
        ).join(unpriced, on=["symbol", "date"], how="semi")
        priced = pl.concat([priced, rescued])
    wanted = needed_sessions(actions, priced, history)
    del priced
    keys = wanted.select(_KEY.alias("_key"))["_key"]
    bars = Lake.load(
        lake, "daily_bars", columns=["symbol", "date", "close"], where=_KEY.is_in(keys.implode())
    )
    official = Lake.load(
        lake,
        "official_closes",
        columns=["symbol", "date", "price"],
        where=_KEY.is_in(keys.implode()),
    )
    return closing_prices(bars, official)


_HAS_CLOSE = pl.col("close").is_not_null()
#: One string per ticker and day, to pick rows by while they are read.
_KEY = pl.concat_str([pl.col("symbol"), pl.col("date").cast(pl.String)], separator="|")


def closing_prices(bars: pl.DataFrame, official: pl.DataFrame) -> pl.DataFrame:
    if official.is_empty():
        return bars
    return (
        bars.join(official, on=["symbol", "date"], how="left")
        .with_columns(close=pl.coalesce("price", "close"))
        .drop("price")
    )
