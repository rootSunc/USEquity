"""Recompute ``security_events`` when what it is derived from changed."""

from __future__ import annotations

import polars as pl
from equitylake_core.lake import Lake
from equitylake_core.lock import lake_lock

from usequity.datasets import security_events
from usequity.health import Report
from usequity.steps import derivations


def compute(lake: Lake) -> pl.DataFrame:
    """``security_events`` from what the lake stores now."""
    attributes = Lake.load(lake, "security_attributes")
    securities = Lake.load(lake, "securities")
    gone = securities.filter(~pl.col("active").fill_null(False))
    ciks = gone["cik"].drop_nulls().unique().to_list()
    filings = _load(
        lake,
        "filings",
        columns=["cik", "accession", "form", "filed", "items"],
        where=pl.col("cik").is_in(ciks) & pl.col("form").is_in(security_events.FORMS),
    )
    filed = _load(lake, "filings", columns=["cik", "filed"], where=pl.col("cik").is_in(ciks))
    issuers = _load(lake, "issuers", columns=["cik", "sic"])
    symbols = attributes.filter(pl.col("security_id").is_in(gone["security_id"].to_list()))
    bars = Lake.load(
        lake,
        "daily_bars",
        columns=["symbol", "trade_date"],
        where=pl.col("symbol").is_in(symbols["symbol"].unique().to_list()),
    )
    return security_events.derive(
        attributes,
        securities,
        filings,
        issuers,
        security_events.last_bars(symbols, bars),
        filed,
    )


def _load(lake: Lake, name: str, **options) -> pl.DataFrame:
    with lake.catalog() as catalog:
        present = catalog.has_table(name)
    if present:
        return Lake.load(lake, name, **options)
    frame = pl.DataFrame(schema={c: pl.String for c in options["columns"]})
    return frame.with_columns(pl.col("filed").cast(pl.Date)) if "filed" in frame.columns else frame


def rederive(lake: Lake, report: Report) -> None:
    """Recompute when the rule or an input changed since the last build."""
    with lake_lock(lake.root):
        if not derivations.due(lake, "security_events"):
            return
        events = compute(lake)
        with lake.write("security-events") as write:
            if write.replace("security_events", events) != events.height:
                raise ValueError("security_events: derived rows were rejected")
            derivations.built(write, "security_events")
            commit = write.commit(message="security_events")
    if commit is not None:
        report.commits.append(commit)
