"""Applying adjustment factors to raw bars when they are read.

A factor row is one ex-date's own multiplier for every earlier price of the
security. A bar is restated by the product of the rows after it, followed
through every ticker the security had: a split under today's ticker restates
the bars stored under an earlier one, and not those of another security that
used either ticker. A bar after the last event is already on today's scale.
"""

from __future__ import annotations

import polars as pl

from usequity.identity import OWNER

#: Prices that scale with a share. Volume scales the other way, and only for splits.
PRICES = ("open", "high", "low", "close", "vwap", "official_close")
MODES = ("split", "total_return")


def _owned(frame: pl.DataFrame) -> pl.DataFrame:
    if "security_id" not in frame.columns:
        frame = frame.with_columns(pl.lit(None, dtype=pl.String).alias("security_id"))
    return frame.with_columns(OWNER.alias("_owner"))


def apply_adjustment(bars: pl.DataFrame, factors: pl.DataFrame, mode: str) -> pl.DataFrame:
    """*bars* with prices, and volume, restated by *mode*; rows keep their order.

    ``split`` restates earlier prices and volumes for splits only.
    ``total_return`` also removes the drop a USD cash dividend leaves in the price.
    Both frames say whose each row is in ``security_id``; a row without one is
    chained by its ticker alone.
    """
    if mode not in MODES:
        raise ValueError(f"adjust must be one of {', '.join(MODES)}, not {mode!r}")
    if bars.is_empty():
        return bars
    steps = (
        _owned(factors)
        .group_by("_owner", "ex_date")
        .agg(pl.col("split_factor").product(), pl.col("dividend_factor").product())
        .sort("_owner", "ex_date")
        .select(
            "_owner",
            (pl.col("ex_date") - pl.duration(days=1)).alias("_through"),
            pl.col("split_factor").cum_prod(reverse=True).over("_owner").alias("_split"),
            pl.col("dividend_factor").cum_prod(reverse=True).over("_owner").alias("_dividend"),
        )
    )
    joined = (
        _owned(bars)
        .with_row_index("_row")
        .sort("_owner", "date")
        .join_asof(
            steps,
            left_on="date",
            right_on="_through",
            by="_owner",
            strategy="forward",
            check_sortedness=False,
        )
        .sort("_row")
    )
    split = pl.col("_split").fill_null(1.0)
    price = split * (pl.col("_dividend").fill_null(1.0) if mode == "total_return" else 1.0)
    restated = [
        (pl.col(column) * price).alias(column) for column in PRICES if column in bars.columns
    ]
    if "volume" in bars.columns:
        restated.append((pl.col("volume") / split).alias("volume"))
    return joined.with_columns(restated).select(bars.columns)
