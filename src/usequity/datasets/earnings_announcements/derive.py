"""Earnings releases from ``filing_events``, placed against the trading calendar."""

from __future__ import annotations

import polars as pl

#: The market's clock, for the New York date of an announcement.
ZONE = "America/New_York"

_SCHEMA = {
    "cik": pl.String,
    "accession": pl.String,
    "announced_at": pl.Datetime("us", "UTC"),
    "filed": pl.Date,
    "event_date": pl.Date,
    "timing": pl.String,
    "reaction_date": pl.Date,
}


def derive(events: pl.DataFrame, calendar: pl.DataFrame) -> pl.DataFrame:
    """``earnings_announcements`` from ``filing_events`` and ``trading_calendar``."""
    found = (
        events.filter((pl.col("event_type") == "earnings") & (pl.col("form") == "8-K"))
        .unique(["cik", "accession"], keep="first", maintain_order=True)
        .select(
            "cik",
            "accession",
            pl.col("accepted_at").dt.convert_time_zone("UTC").alias("announced_at"),
            "filed",
            "event_date",
        )
    )
    if found.is_empty():
        return pl.DataFrame(schema=_SCHEMA)
    sessions = calendar.select(
        "trade_date",
        pl.col("open_at").dt.convert_time_zone("UTC"),
        pl.col("close_at").dt.convert_time_zone("UTC"),
    ).sort("close_at")
    if sessions.is_empty():
        return found.with_columns(
            timing=pl.lit(None, pl.String), reaction_date=pl.lit(None, pl.Date)
        ).select(list(_SCHEMA))
    first, last = sessions["trade_date"].min(), sessions["trade_date"].max()
    local = pl.col("announced_at").dt.convert_time_zone(ZONE).dt.date()
    placed = (
        found.with_columns(_day=local)
        .sort("announced_at")
        .join(sessions.rename({"trade_date": "_day"}), on="_day", how="left")
        .join_asof(
            sessions.select(pl.col("close_at").alias("_next_close"), "trade_date"),
            left_on="announced_at",
            right_on="_next_close",
            strategy="forward",
            allow_exact_matches=False,
        )
    )
    reached = pl.col("_day").is_between(first, last)
    timing = (
        pl.when(~reached)
        .then(pl.lit(None, pl.String))
        .when(pl.col("open_at").is_null())
        .then(pl.lit("non_session"))
        .when(pl.col("announced_at") < pl.col("open_at"))
        .then(pl.lit("before_open"))
        .when(pl.col("announced_at") < pl.col("close_at"))
        .then(pl.lit("during_session"))
        .otherwise(pl.lit("after_close"))
    )
    return (
        placed.with_columns(
            timing=timing,
            reaction_date=pl.when(reached).then(pl.col("trade_date")),
        )
        .select(list(_SCHEMA))
        .sort("cik", "filed", "accession")
    )
