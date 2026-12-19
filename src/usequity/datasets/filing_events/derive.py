"""Each 8-K item as an event: the rule from item number and filing day to event type."""

from __future__ import annotations

import polars as pl

from usequity.datasets.filing_events.items import (
    EXHIBITS,
    ITEMS,
    LEGACY_ITEMS,
    REG_FD,
)

FORMS = ("8-K", "8-K/A")


def derive(filings: pl.DataFrame) -> pl.DataFrame:
    """``filing_events`` from ``filings`` (cik, accession, form, items, report_date, filed, accepted_at)."""
    items = (
        filings.filter(pl.col("form").is_in(FORMS) & pl.col("items").is_not_null())
        .with_columns(item=pl.col("items").str.split(","))
        .explode("item")
        .with_columns(pl.col("item").str.strip_chars())
        .filter((pl.col("item") != "") & ~pl.col("item").is_in(sorted(EXHIBITS)))
    )
    # The numbering, not the day, says which list an item is from: on 2004-08-23
    # some filers still used the old numbers.
    legacy = ~pl.col("item").str.contains(".", literal=True)
    event_type = (
        pl.when(legacy & (pl.col("item") == "9"))
        .then(
            pl.when(pl.col("filed") >= REG_FD)
            .then(pl.lit("reg_fd"))
            .otherwise(pl.lit("unregistered_equity_sale"))
        )
        .when(legacy)
        .then(pl.col("item").replace_strict(LEGACY_ITEMS, default="unclassified"))
        .otherwise(pl.col("item").replace_strict(ITEMS, default="unclassified"))
    )
    return (
        items.with_columns(event_type=event_type, event_date=pl.col("report_date"))
        .select(
            "cik", "accession", "item", "event_type", "form", "event_date", "filed", "accepted_at"
        )
        .unique(["cik", "accession", "item"], keep="first", maintain_order=True)
    )
