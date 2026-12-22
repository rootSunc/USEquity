"""Measure three consecutive exchange sessions beginning on the reaction date."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import polars as pl

from usequity import open_lake
from usequity.sample import example_options

HORIZON = 3


def run(
    root: str | Path,
    start: date | None = None,
    end: date | None = None,
    snapshot: int | None = None,
) -> dict:
    lake = open_lake(root)
    at = lake.snapshot() if snapshot is None else snapshot
    window = dict(start=start, end=end, snapshot=at)

    # Include filings at the right boundary whose reaction is still outside
    # the sample, and reactions at the left boundary to earlier filings.
    def inside(field):
        return pl.col(field).is_between(start or date.min, end or date.max)

    events = lake.load(
        "earnings_announcements", snapshot=at, where=inside("filed") | inside("reaction_date")
    ).with_row_index("event")
    returns = lake.load("returns", universe="listed_common", **window)
    calendar = (
        lake.load("trading_calendar", snapshot=at, columns=["trade_date"])
        .sort("trade_date")
        .with_columns(prior=pl.col("trade_date").shift())
    )
    sessions = calendar.filter(inside("trade_date"))
    if not returns.is_empty():
        sessions = sessions.filter(
            pl.col("trade_date").is_between(
                returns["trade_date"].min(), returns["trade_date"].max()
            )
        )
    else:
        sessions = sessions.clear()
    windows = sessions.select(
        reaction_date=pl.col("trade_date"),
        days=pl.concat_list([pl.col("trade_date").shift(-i) for i in range(HORIZON)]),
    )
    on_calendar = events.join(windows, on="reaction_date", how="inner")
    complete = on_calendar.filter(pl.col("days").list.last().is_not_null())
    # One observation per filing and eligible common share class. The symbol
    # at reaction is only a label. Follow security_id across later renames.
    classes = (
        lake.load("securities", snapshot=at)
        .filter(pl.col("asset_type") == "CS")
        .select("cik", "security_id")
    )
    history = lake.load("security_attributes", snapshot=at).filter(
        pl.col("line").ne_missing("when_issued")
    )
    pairs = (
        complete.join(classes, on="cik")
        .join(history.select("security_id", "symbol", "start_date", "end_date"), on="security_id")
        .filter(
            (pl.col("start_date").is_null() | (pl.col("start_date") <= pl.col("reaction_date")))
            & (pl.col("end_date").is_null() | (pl.col("end_date") >= pl.col("reaction_date")))
        )
        .sort("event", "security_id", "symbol")
        .unique(["event", "security_id"], maintain_order=True)
    )
    bars = lake.load("daily_bars", columns=["trade_date", "symbol", "volume"], **window)
    observed = (
        returns.join(bars.select("symbol", "trade_date", "volume"), on=["symbol", "trade_date"])
        .join(calendar, on="trade_date")
        .filter(
            (pl.col("volume") > 0)
            & pl.col("ret").is_finite()
            & (pl.col("prev_date") == pl.col("prior"))
        )
        .select("security_id", "trade_date", "ret")
    )
    measured = (
        pairs.explode("days")
        .rename({"days": "trade_date"})
        .join(observed, on=["security_id", "trade_date"], how="left")
        .group_by("event", "accession", "reaction_date", "security_id", "symbol")
        .agg(
            pl.len().alias("rows"),
            pl.col("ret").count().alias("sessions"),
            ((1 + pl.col("ret")).product() - 1).alias("drift"),
        )
        .filter((pl.col("sessions") == HORIZON) & (pl.col("rows") == HORIZON))
        .sort("reaction_date", "accession", "security_id")
    )
    return {
        "events": measured.drop("event", "rows").to_dicts(),
        "coverage": {
            "announcements": events.height,
            "outside_or_no_reaction": events.height - on_calendar.height,
            "short_calendar": on_calendar.height - complete.height,
            "no_eligible_identity": complete.height - pairs["event"].n_unique(),
            "eligible_pairs": pairs.height,
            "incomplete_or_suspended": pairs.height - measured.height,
            "complete_pairs": measured.height,
            "covered_announcements": measured["event"].n_unique(),
        },
    }


def main(argv: list[str] | None = None) -> int:
    found = run(**example_options(argv))
    print("coverage", found["coverage"])
    for event in found["events"][:10]:
        print(
            f"{event['symbol']}  {event['reaction_date']}  {event['sessions']} sessions  drift {event['drift']:.4f}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
