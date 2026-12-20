"""Tie each CUSIP to a security through the tickers it failed to deliver under.

A fails-to-deliver row gives a CUSIP and the ticker it traded under that
day, spelled without punctuation (``BRKB`` for the lake's ``BRK.B``). A ticker
is matched as spelled first, then by its letters and digits alone. Only days
from *since* on are used: before the lake's first bar a ticker's interval may
start unknown, and could name the wrong holder.
"""

from __future__ import annotations

from datetime import date

import polars as pl

from usequity.intervals import attach

#: The share of a CUSIP's resolved days that must name one security.
AGREEMENT = 0.9

SCHEMA = {
    "cusip": pl.String,
    "security_id": pl.String,
    "symbol": pl.String,
    "first_seen": pl.Date,
    "last_seen": pl.Date,
    "days": pl.Int32,
    "agreement": pl.Float64,
}


def _compact(column: str) -> pl.Expr:
    return pl.col(column).str.to_uppercase().str.replace_all(r"[^A-Z0-9]", "")


def derive(fails: pl.DataFrame, attributes: pl.DataFrame, since: date) -> pl.DataFrame:
    """One row per CUSIP whose resolved days agree on a security (:data:`SCHEMA`).

    *fails* holds ``settlement_date``, ``cusip`` and ``symbol``; *attributes*
    is ``security_attributes``.
    """
    days = (
        fails.filter((pl.col("settlement_date") >= since) & pl.col("symbol").is_not_null())
        .select("cusip", pl.col("symbol").alias("ftd_symbol"), "settlement_date")
        .unique()
    )
    if days.is_empty() or attributes.is_empty():
        return pl.DataFrame(schema=SCHEMA)
    exact = attach(days.with_columns(symbol=pl.col("ftd_symbol")), attributes, "settlement_date")
    # Tickers the lake spells with punctuation, matched by their letters alone. Two
    # tickers alike once compacted are left out: the letters would not say which.
    compacted = attributes.with_columns(_compact("symbol").alias("compact"))
    alike = compacted.group_by("compact").agg(pl.col("symbol").n_unique().alias("n"))
    plain = compacted.join(alike.filter(pl.col("n") == 1), on="compact").with_columns(
        symbol=pl.col("compact")
    )
    rest = exact.filter(pl.col("security_id").is_null()).drop("security_id")
    loose = attach(
        rest.with_columns(symbol=_compact("ftd_symbol")), plain.drop("compact"), "settlement_date"
    )
    resolved = pl.concat(
        [
            exact.filter(pl.col("security_id").is_not_null()),
            loose.filter(pl.col("security_id").is_not_null()),
        ],
        how="vertical_relaxed",
    )
    if resolved.is_empty():
        return pl.DataFrame(schema=SCHEMA)
    counted = (
        resolved.group_by("cusip", "security_id")
        .agg(
            pl.len().alias("days"),
            pl.col("settlement_date").min().alias("first_seen"),
            pl.col("settlement_date").max().alias("last_seen"),
            pl.col("ftd_symbol").sort_by("settlement_date").last().alias("symbol"),
        )
        .with_columns(agreement=pl.col("days") / pl.col("days").sum().over("cusip"))
    )
    return (
        counted.filter(pl.col("agreement") >= AGREEMENT)
        .select(list(SCHEMA))
        .cast(SCHEMA)
        .sort("cusip")
    )
