"""Pure joins of a frame onto symbol intervals. No lake and no market calendar."""

from __future__ import annotations

import polars as pl


def attach(frame: pl.DataFrame, history: pl.DataFrame, time: str) -> pl.DataFrame:
    """*frame* with a ``security_id`` column: NULL where no interval covers the row."""
    indexed = frame.with_row_index("_row")
    matched = (
        indexed.select("_row", "symbol", time)
        .join(history, on="symbol", how="inner")
        .filter(
            (pl.col(time) >= pl.col("start_date"))
            & (pl.col("end_date").is_null() | (pl.col(time) <= pl.col("end_date")))
        )
        .unique("_row", keep="first", maintain_order=True)
        .select("_row", "security_id")
    )
    return indexed.join(matched, on="_row", how="left").drop("_row")
