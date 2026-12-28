"""Measure how far today's survivors overstate an equal-weight buy-and-hold portfolio."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import polars as pl

from usequity import open_lake
from usequity.sample import example_options


def _growth(rows: pl.DataFrame) -> float:
    """Hold from the first close. Spread each delisting payout across the remaining stocks."""
    daily = (
        rows.sort("security_id", "trade_date")
        .with_columns(close=pl.col("ordinary").cum_prod().over("security_id"))
        .with_columns(previous=pl.col("close").shift(1, fill_value=1.0).over("security_id"))
        .group_by("trade_date")
        .agg((pl.col("close") * pl.col("terminal")).sum() / pl.col("previous").sum())
    )
    return daily["close"].product() - 1


def run(
    root: str | Path,
    start: date | None = None,
    end: date | None = None,
    snapshot: int | None = None,
) -> dict:
    lake = open_lake(root)
    snapshot = snapshot or lake.snapshot()
    returns = lake.load("returns", start=start, end=end, snapshot=snapshot)
    first, last = returns["trade_date"].min(), returns["trade_date"].max()
    members = lake.load(
        "returns", universe="listed_common", start=first, end=first, snapshot=snapshot
    )["security_id"].drop_nulls()
    # Unknown ordinary returns and unknown payouts keep the last known value.
    held = returns.filter(
        pl.col("trade_date") > first, pl.col("security_id").is_in(members.unique().implode())
    ).select(
        "trade_date",
        "security_id",
        ordinary=1 + pl.col("ret").fill_null(0),
        terminal=1 + pl.col("delisting_return").fill_null(0),
        paid=pl.col("delisting_return").is_not_null(),
    )
    ends = held.group_by("security_id").agg(pl.col("trade_date").max(), pl.col("paid").any())
    gone = ends.filter(pl.col("trade_date") < last)
    survivors = held.join(gone, on="security_id", how="anti")
    everyone, only_survivors = _growth(held), _growth(survivors)
    return {
        "snapshot": snapshot,
        "first": first,
        "last": last,
        "stocks": ends.height,
        "delisted": gone.height,
        "unknown_payouts": gone.filter(~pl.col("paid")).height,
        "all_stocks": everyone,
        "survivors_only": only_survivors,
        "overstated_by": only_survivors - everyone,
    }


def main(argv: list[str] | None = None) -> int:
    for name, value in run(**example_options(argv)).items():
        print(name, f"{value:+.2%}" if isinstance(value, float) else value)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
