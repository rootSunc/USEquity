"""Compare two daily equal-weight portfolios using identical security-days."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import polars as pl

from usequity import open_lake
from usequity.datasets.returns.spec import DELISTING_RETURN_ESTIMATED, DELISTING_RETURN_MISSING
from usequity.sample import example_options


def run(
    root: str | Path,
    start: date | None = None,
    end: date | None = None,
    snapshot: int | None = None,
) -> dict:
    lake = open_lake(root)
    returns = lake.load(
        "returns", universe="listed_common", start=start, end=end, snapshot=snapshot
    )
    known = pl.col("delisting_return").is_finite().fill_null(False)
    missing = pl.col("flags").list.contains(DELISTING_RETURN_MISSING).fill_null(False)
    estimate = pl.col("flags").list.contains(DELISTING_RETURN_ESTIMATED).fill_null(False)
    valid = pl.col("ret").is_finite().fill_null(False)
    sample = returns.filter(valid & ~missing & (known | pl.col("delisting_return").is_null()))
    # On a regular day the terminal multiplier is one. An explicitly missing
    # terminal value or absent ordinary return removes the row from both legs.
    daily = (
        sample.group_by("trade_date")
        .agg(
            (1 + pl.col("ret")).mean().alias("baseline"),
            ((1 + pl.col("ret")) * (1 + pl.col("delisting_return").fill_null(0)))
            .mean()
            .alias("adjusted"),
        )
        .sort("trade_date")
    )
    marked = sample.filter(known)
    return {
        "without": daily["baseline"].product() - 1 if daily.height else None,
        "with": daily["adjusted"].product() - 1 if daily.height else None,
        "delistings": marked.height,
        "symbols": marked["symbol"].to_list(),
        "coverage": {
            "rows": returns.height,
            "paired_rows": sample.height,
            "securities": sample["security_id"].n_unique(),
            "sessions": daily.height,
            "missing_returns": returns.filter(~valid).height,
            "excluded_terminal_values": returns.filter(known & ~valid).height,
            "estimated": marked.filter(estimate).height,
            "unestimated": marked.filter(~estimate).height,
            "missing_terminal": returns.filter(missing).height,
        },
    }


def main(argv: list[str] | None = None) -> int:
    found = run(**example_options(argv))
    print("coverage", found["coverage"])
    print("delistings (first 10)", ", ".join(found["symbols"][:10]) or "none")
    print("without delisting returns", found["without"])
    print("with delisting returns", found["with"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
