"""The next intervals of ``industry_classification`` from today's ``issuers``."""

from __future__ import annotations

from datetime import date, timedelta

import polars as pl

SCHEMA = {
    "cik": pl.String,
    "sic": pl.String,
    "sic_description": pl.String,
    "start_date": pl.Date,
    "end_date": pl.Date,
    "start_basis": pl.String,
    "source": pl.String,
}


def advance(stored: pl.DataFrame, issuers: pl.DataFrame, today: date) -> pl.DataFrame:
    """*stored* intervals moved on to what *issuers* says on *today*.

    An issuer seen for the first time opens an interval (``first_seen``); one
    whose code differs from its open interval closes it the day before and
    opens one (``changed``). An issuer without a code, or no longer in
    *issuers*, keeps its intervals as they are. A day run twice changes nothing.
    """
    stored = (
        stored.select(list(SCHEMA)).cast(SCHEMA) if stored.height else pl.DataFrame(schema=SCHEMA)
    )
    seen = (
        issuers.filter(pl.col("sic").is_not_null() & (pl.col("sic") != ""))
        .select("cik", "sic", "sic_description")
        .unique("cik", keep="first")
    )
    current = stored.filter(pl.col("end_date").is_null())
    compared = seen.join(current.select("cik", pl.col("sic").alias("_held")), on="cik", how="left")
    new = compared.filter(pl.col("_held").is_null())
    moved = compared.filter(pl.col("_held").is_not_null() & (pl.col("_held") != pl.col("sic")))
    closed = pl.col("cik").is_in(moved["cik"].implode()) & pl.col("end_date").is_null()
    kept = stored.with_columns(
        end_date=pl.when(closed).then(pl.lit(today - timedelta(days=1))).otherwise("end_date")
    )
    opened = pl.concat(
        [
            new.select("cik", "sic", "sic_description").with_columns(
                start_basis=pl.lit("first_seen")
            ),
            moved.select("cik", "sic", "sic_description").with_columns(
                start_basis=pl.lit("changed")
            ),
        ]
    ).with_columns(start_date=pl.lit(today), end_date=pl.lit(None, pl.Date), source=pl.lit("sec"))
    return pl.concat([kept, opened.select(list(SCHEMA))]).sort("cik", "start_date")
