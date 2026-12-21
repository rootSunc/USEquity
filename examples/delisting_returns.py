"""What delisting returns do to a portfolio.

On a delisted security's last bar, ``returns.delisting_return`` is the return
from that close to what a holder got. A portfolio that compounds only ``ret``
stops at the last close and misses that last step.

    uv run python examples/delisting_returns.py
    uv run python examples/delisting_returns.py /path/to/lake
"""

from __future__ import annotations

import sys
from pathlib import Path

import polars as pl

from usequity import open_lake
from usequity.sample import build


def run(root: str | Path) -> dict:
    """Equal-weight growth with and without each delisting return."""
    lake = open_lake(root)
    returns = lake.load("returns", universe="listed_common")
    daily = (
        returns.with_columns(
            pl.when(pl.col("delisting_return").is_null())
            .then(pl.col("ret"))
            .otherwise((1 + pl.col("ret").fill_null(0)) * (1 + pl.col("delisting_return")) - 1)
            .alias("with_delisting")
        )
        .group_by("trade_date")
        .agg(
            pl.col("ret").mean().alias("without"),
            pl.col("with_delisting").mean().alias("with"),
        )
        .sort("trade_date")
    )
    without = _growth(daily["without"])
    with_delisting = _growth(daily["with"])
    marked = returns.filter(pl.col("delisting_return").is_not_null())
    return {
        "without": without,
        "with": with_delisting,
        "delistings": marked.height,
        "symbols": marked["symbol"].to_list(),
    }


def _growth(values: pl.Series) -> float:
    growth = 1.0
    for value in values.drop_nulls().to_list():
        growth *= 1 + value
    return growth - 1


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args:
        root = Path(args[0])
    else:
        root = Path("sample-lake")
        if not (root / "catalog.sqlite").is_file():
            build(root)
    found = run(root)
    print(f"delistings: {found['delistings']} ({', '.join(found['symbols']) or 'none'})")
    print(f"without delisting returns: {found['without']:.4f}")
    print(f"with delisting returns:    {found['with']:.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
