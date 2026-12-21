"""Momentum without survivorship bias.

Rank listed common stocks by the return they already made, then hold the
leaders. A name that later delists stays in the rank for the days it traded:
dropping it because it is gone today is the bias this lake is built to avoid.

    uv run python examples/momentum.py
    uv run python examples/momentum.py /path/to/lake
"""

from __future__ import annotations

import sys
from pathlib import Path

import polars as pl

from usequity import open_lake
from usequity.sample import build


def run(root: str | Path) -> dict:
    """Formation ranks and the names that later left the lake."""
    lake = open_lake(root)
    returns = lake.load("returns", universe="listed_common")
    securities = lake.load("securities")
    sessions = returns["trade_date"].unique().sort().to_list()
    if len(sessions) < 4:
        raise ValueError("momentum needs at least four sessions")
    cut = sessions[len(sessions) // 2]
    formed = (
        returns.filter(pl.col("trade_date") <= cut)
        .group_by("security_id")
        .agg(pl.col("ret").drop_nulls().add(1).product().alias("growth"))
        .with_columns((pl.col("growth") - 1).alias("formation_return"))
        .sort("formation_return", descending=True)
    )
    held = formed.head(max(1, formed.height // 2))
    gone = securities.filter(~pl.col("active"))["security_id"].to_list()
    delisted_in_rank = [name for name in formed["security_id"].to_list() if name in gone]
    return {
        "cut": cut,
        "ranked": formed["security_id"].to_list(),
        "held": held["security_id"].to_list(),
        "delisted_in_rank": delisted_in_rank,
    }


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args:
        root = Path(args[0])
    else:
        root = Path("sample-lake")
        if not (root / "catalog.sqlite").is_file():
            build(root)
    found = run(root)
    print(f"formation through {found['cut']}")
    print("ranked:", ", ".join(found["ranked"]))
    print("held:", ", ".join(found["held"]))
    print("delisted names still in the rank:", ", ".join(found["delisted_in_rank"]) or "none")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
