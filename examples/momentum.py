"""Rank common stocks trading at formation by their observed formation returns."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import polars as pl

from usequity import open_lake
from usequity.sample import example_options


def run(
    root: str | Path,
    start: date | None = None,
    end: date | None = None,
    snapshot: int | None = None,
) -> dict:
    lake = open_lake(root)
    at = lake.snapshot() if snapshot is None else snapshot
    window = dict(start=start, end=end, snapshot=at)
    sessions = lake.load("trading_calendar", **window)["trade_date"].sort()
    if start is None or end is None:
        dates = lake.load("returns", columns=["trade_date"], **window)["trade_date"]
        if dates.is_empty():
            raise ValueError("no returns in this window")
        sessions = sessions.filter(sessions.is_between(start or dates.min(), end or dates.max()))
    if len(sessions) < 4:
        raise ValueError("momentum needs at least four sessions")
    cut = sessions[len(sessions) // 2]
    history = lake.load("returns", start=start, end=cut, universe="listed_common", snapshot=at)
    bars = lake.load("daily_bars", start=cut, end=cut, snapshot=at, columns=["symbol", "volume"])
    tradable = history.filter(
        (pl.col("trade_date") == cut)
        & pl.col("security_id").is_not_null()
        & pl.col("ret").is_finite()
    ).join(bars.filter(pl.col("volume") > 0), on="symbol", how="semi")
    # The current active flag is used only for the retrospective diagnostic below.
    formed = (
        history.join(tradable, on="security_id", how="semi")
        .filter(pl.col("ret").is_finite())
        .group_by("security_id")
        .agg((pl.col("ret") + 1).product().alias("growth"))
        .sort(["growth", "security_id"], descending=[True, False])
    )
    ranked = formed["security_id"].to_list()
    securities = lake.load("securities", snapshot=at)
    later = set(securities.filter(pl.col("delist_date") > cut)["security_id"])
    candidates = history["security_id"].drop_nulls().n_unique()
    return {
        "cut": cut,
        "ranked": ranked,
        "held": ranked[: max(1, len(ranked) // 2)],
        "delisted_in_rank": [name for name in ranked if name in later],
        "coverage": {
            "candidates": candidates,
            "ranked": len(ranked),
            "unavailable_at_cut": candidates - len(ranked),
            "missing_returns": history["ret"].null_count(),
        },
    }


def main(argv: list[str] | None = None) -> int:
    found = run(**example_options(argv))
    print(f"formation through {found['cut']}", found["coverage"])
    print("ranked (first 10)", ", ".join(found["ranked"][:10]))
    print("held (first 10)", ", ".join(found["held"][:10]))
    print("later delistings (first 10)", ", ".join(found["delisted_in_rank"][:10]) or "none")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
