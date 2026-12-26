"""Pure derivation of daily US equity ``market_breadth``. Pure frames, no lake."""

from __future__ import annotations

import polars as pl

from usequity.datasets.market_breadth.spec import EQUITY_TYPES
from usequity.intervals import attach

SMA_SHORT = 50
SMA_LONG = 200
HIGH_LOW_WINDOW = 252

SCHEMA: dict[str, pl.DataType] = {
    "trade_date": pl.Date,
    "total_count": pl.Int32,
    "advance_count": pl.Int32,
    "decline_count": pl.Int32,
    "advance_ratio": pl.Float64,
    "above_sma50_count": pl.Int32,
    "above_sma50_total": pl.Int32,
    "above_sma50_share": pl.Float64,
    "above_sma200_count": pl.Int32,
    "above_sma200_total": pl.Int32,
    "above_sma200_share": pl.Float64,
    "new_high_52w_count": pl.Int32,
    "new_low_52w_count": pl.Int32,
    "new_52w_total": pl.Int32,
    "new_high_52w_share": pl.Float64,
    "new_low_52w_share": pl.Float64,
}


def _regular_history(history: pl.DataFrame) -> pl.DataFrame:
    if "line" not in history.columns:
        return history
    return history.filter(pl.col("line").is_null() | (pl.col("line") != "when_issued"))


def derive(
    bars: pl.DataFrame,
    returns: pl.DataFrame,
    securities: pl.DataFrame,
    history: pl.DataFrame,
) -> pl.DataFrame:
    """Compute daily market breadth over regular-line common stocks and ADRs."""
    if bars.is_empty() or securities.is_empty() or history.is_empty():
        return pl.DataFrame(schema=SCHEMA)

    eligible_ids = (
        securities.filter(pl.col("asset_type").is_in(list(EQUITY_TYPES)))
        .select("security_id")
        .drop_nulls()
        .unique()
    )
    if eligible_ids.is_empty():
        return pl.DataFrame(schema=SCHEMA)

    regular = _regular_history(history).join(eligible_ids, on="security_id", how="semi")
    if regular.is_empty():
        return pl.DataFrame(schema=SCHEMA)

    clean_bars = (
        bars.select("trade_date", "symbol", pl.col("close").cast(pl.Float64))
        .drop_nulls(["trade_date", "symbol", "close"])
        .filter(pl.col("close").is_finite() & (pl.col("close") > 0))
    )
    if clean_bars.is_empty():
        return pl.DataFrame(schema=SCHEMA)

    attached = (
        attach(clean_bars, regular, "trade_date")
        .drop_nulls("security_id")
        .sort(["security_id", "trade_date", "symbol"])
        .unique(subset=["security_id", "trade_date"], keep="last")
        .sort(["security_id", "trade_date"])
    )
    if attached.is_empty():
        return pl.DataFrame(schema=SCHEMA)

    has_returns = not returns.is_empty() and {"trade_date", "symbol", "ret"} <= set(returns.columns)
    if has_returns:
        clean_rets = (
            returns.select("trade_date", "symbol", pl.col("ret").cast(pl.Float64))
            .drop_nulls(["trade_date", "symbol", "ret"])
            .filter(pl.col("ret").is_finite() & (pl.col("ret") > -1.0))
            .unique(subset=["trade_date", "symbol"], keep="last")
        )
        frame = attached.join(clean_rets, on=["trade_date", "symbol"], how="left").sort(
            ["security_id", "trade_date"]
        )
        # When returns exist, use returns.ret directly; missing/flagged return rows
        # hold the cumulative level steady rather than injecting raw unadjusted jumps.
        daily_ret_expr = pl.col("ret")
        step_expr = pl.when(pl.col("ret").is_not_null()).then(1.0 + pl.col("ret")).otherwise(1.0)
    else:
        prev_close = pl.col("close").shift(1).over("security_id")
        frame = attached.with_columns(
            pl.when(prev_close.is_not_null() & (prev_close > 0))
            .then(pl.col("close") / prev_close - 1.0)
            .otherwise(None)
            .alias("ret")
        )
        daily_ret_expr = pl.col("ret")
        step_expr = (
            pl.when(pl.col("ret").is_not_null() & (pl.col("ret") > -1.0))
            .then(1.0 + pl.col("ret"))
            .otherwise(1.0)
        )

    enriched = frame.with_columns(
        daily_ret_expr.alias("_ret"),
        step_expr.cum_prod().over("security_id").alias("_level"),
    ).with_columns(
        pl.col("_level")
        .rolling_mean(window_size=SMA_SHORT, min_samples=SMA_SHORT)
        .over("security_id")
        .alias("_sma50"),
        pl.col("_level")
        .rolling_mean(window_size=SMA_LONG, min_samples=SMA_LONG)
        .over("security_id")
        .alias("_sma200"),
        pl.col("_level")
        .rolling_max(window_size=HIGH_LOW_WINDOW, min_samples=HIGH_LOW_WINDOW)
        .over("security_id")
        .alias("_hi252"),
        pl.col("_level")
        .rolling_min(window_size=HIGH_LOW_WINDOW, min_samples=HIGH_LOW_WINDOW)
        .over("security_id")
        .alias("_lo252"),
    )

    eps = 1e-12
    grouped = (
        enriched.group_by("trade_date")
        .agg(
            pl.len().cast(pl.Int32).alias("total_count"),
            (pl.col("_ret") > 0).fill_null(False).sum().cast(pl.Int32).alias("advance_count"),
            (pl.col("_ret") < 0).fill_null(False).sum().cast(pl.Int32).alias("decline_count"),
            (pl.col("_sma50").is_not_null() & (pl.col("_level") > pl.col("_sma50")))
            .sum()
            .cast(pl.Int32)
            .alias("above_sma50_count"),
            pl.col("_sma50").is_not_null().sum().cast(pl.Int32).alias("above_sma50_total"),
            (pl.col("_sma200").is_not_null() & (pl.col("_level") > pl.col("_sma200")))
            .sum()
            .cast(pl.Int32)
            .alias("above_sma200_count"),
            pl.col("_sma200").is_not_null().sum().cast(pl.Int32).alias("above_sma200_total"),
            (pl.col("_hi252").is_not_null() & (pl.col("_level") >= pl.col("_hi252") * (1.0 - eps)))
            .sum()
            .cast(pl.Int32)
            .alias("new_high_52w_count"),
            (pl.col("_lo252").is_not_null() & (pl.col("_level") <= pl.col("_lo252") * (1.0 + eps)))
            .sum()
            .cast(pl.Int32)
            .alias("new_low_52w_count"),
            pl.col("_hi252").is_not_null().sum().cast(pl.Int32).alias("new_52w_total"),
        )
        .with_columns(
            pl.when((pl.col("advance_count") + pl.col("decline_count")) > 0)
            .then(
                pl.col("advance_count").cast(pl.Float64)
                / (pl.col("advance_count") + pl.col("decline_count")).cast(pl.Float64)
            )
            .otherwise(None)
            .alias("advance_ratio"),
            pl.when(pl.col("above_sma50_total") > 0)
            .then(
                pl.col("above_sma50_count").cast(pl.Float64)
                / pl.col("above_sma50_total").cast(pl.Float64)
            )
            .otherwise(None)
            .alias("above_sma50_share"),
            pl.when(pl.col("above_sma200_total") > 0)
            .then(
                pl.col("above_sma200_count").cast(pl.Float64)
                / pl.col("above_sma200_total").cast(pl.Float64)
            )
            .otherwise(None)
            .alias("above_sma200_share"),
            pl.when(pl.col("new_52w_total") > 0)
            .then(
                pl.col("new_high_52w_count").cast(pl.Float64)
                / pl.col("new_52w_total").cast(pl.Float64)
            )
            .otherwise(None)
            .alias("new_high_52w_share"),
            pl.when(pl.col("new_52w_total") > 0)
            .then(
                pl.col("new_low_52w_count").cast(pl.Float64)
                / pl.col("new_52w_total").cast(pl.Float64)
            )
            .otherwise(None)
            .alias("new_low_52w_share"),
        )
        .select(list(SCHEMA))
        .sort("trade_date")
    )
    return grouped.cast(SCHEMA)
