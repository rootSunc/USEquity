"""The closing prices used to derive adjustment factors."""

from __future__ import annotations

import polars as pl
from equitylake_core.lake import Lake


def closes(lake: Lake) -> pl.DataFrame:
    """Every stored session's close for pricing dividends: the official close where known.

    ``symbol``, ``date``, ``close``. Alpaca's own close is the last sale, which for
    a thinly traded name, or a fund before mid-2022, is not the official close.
    """
    bars = Lake.load(lake, "daily_bars", columns=["symbol", "date", "close"])
    official = Lake.load(lake, "official_closes", columns=["symbol", "date", "price"])
    return closing_prices(bars, official)


def closing_prices(bars: pl.DataFrame, official: pl.DataFrame) -> pl.DataFrame:
    if official.is_empty():
        return bars
    return (
        bars.join(official, on=["symbol", "date"], how="left")
        .with_columns(close=pl.coalesce("price", "close"))
        .drop("price")
    )
