"""Earnings drift, measured from the session the market could react.

``earnings_announcements.reaction_date`` is the first session whose close came
after EDGAR accepted the 8-K. The drift is the security's return from that
session through the next few sessions.

    uv run python examples/earnings_drift.py
    uv run python examples/earnings_drift.py /path/to/lake
"""

from __future__ import annotations

import sys
from pathlib import Path

import polars as pl

from usequity import open_lake
from usequity.sample import build

HORIZON = 3


def run(root: str | Path) -> dict:
    """Each announcement's reaction-window return."""
    lake = open_lake(root)
    events = lake.load("earnings_announcements")
    securities = lake.load("securities", columns=["security_id", "cik", "symbol"])
    returns = lake.load("returns")
    joined = events.join(securities, on="cik", how="inner")
    rows = []
    for event in joined.iter_rows(named=True):
        window = returns.filter(
            (pl.col("security_id") == event["security_id"])
            & (pl.col("trade_date") >= event["reaction_date"])
        ).sort("trade_date")
        held = window.head(HORIZON)
        growth = 1.0
        for value in held["ret"].drop_nulls().to_list():
            growth *= 1 + value
        rows.append(
            {
                "symbol": event["symbol"],
                "reaction_date": event["reaction_date"],
                "sessions": held.height,
                "drift": growth - 1,
            }
        )
    return {"events": rows}


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args:
        root = Path(args[0])
    else:
        root = Path("sample-lake")
        if not (root / "catalog.sqlite").is_file():
            build(root)
    found = run(root)
    print(f"{len(found['events'])} announcement(s)")
    for event in found["events"]:
        print(
            f"{event['symbol']}  {event['reaction_date']}  "
            f"{event['sessions']} session(s)  drift {event['drift']:.4f}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
