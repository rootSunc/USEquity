"""Recompute ``shares_outstanding`` when what it is derived from changed."""

from __future__ import annotations

import polars as pl
from equitylake_core.lake import Lake
from equitylake_core.lock import lake_lock

from usequity.datasets import shares_outstanding
from usequity.datasets.cover_pages.sec import SCHEMA as COVER_SCHEMA
from usequity.datasets.cover_pages.sec import SHARES
from usequity.health import Report
from usequity.intervals import attach
from usequity.steps import derivations


def compute(lake: Lake) -> pl.DataFrame:
    """``shares_outstanding`` from what the lake stores now."""
    history = Lake.load(lake, "security_attributes")
    return shares_outstanding.derive(
        _present(lake, "cover_pages", COVER_SCHEMA),
        _present(
            lake,
            "financial_facts",
            {
                "cik": pl.String,
                "accession": pl.String,
                "form": pl.String,
                "filed": pl.Date,
                "period_end": pl.Date,
                "value": pl.Float64,
            },
            where=pl.col("concept") == SHARES,
        ),
        _present(
            lake,
            "filings",
            {
                "cik": pl.String,
                "accession": pl.String,
                "accepted_at": pl.Datetime("us", "UTC"),
                "form": pl.String,
                "filed": pl.Date,
            },
        ),
        history,
        _present(
            lake,
            "securities",
            {
                "security_id": pl.String,
                "cik": pl.String,
                "asset_type": pl.String,
                "name": pl.String,
            },
        ),
        spans(_present(lake, "daily_bars", {"symbol": pl.String, "trade_date": pl.Date}), history),
        _present(
            lake,
            "issuers",
            {"cik": pl.String, "name": pl.String, "former_names": pl.List(pl.String)},
        ),
    )


def spans(bars: pl.DataFrame, history: pl.DataFrame) -> pl.DataFrame:
    """Each security's first and last bar, read from each ticker's first and last bar of a month."""
    ends = (
        bars.group_by("symbol", pl.col("trade_date").dt.truncate("1mo").alias("_month"))
        .agg(pl.col("trade_date").min().alias("_first"), pl.col("trade_date").max().alias("_last"))
        .unpivot(index=["symbol"], on=["_first", "_last"], value_name="trade_date")
        .select("symbol", "trade_date")
    )
    return (
        attach(ends, history, "trade_date")
        .drop_nulls("security_id")
        .group_by("security_id")
        .agg(
            pl.col("trade_date").min().alias("first_bar"),
            pl.col("trade_date").max().alias("last_bar"),
        )
    )


def _present(lake: Lake, name: str, schema: dict, **options) -> pl.DataFrame:
    with lake.catalog() as catalog:
        present = catalog.has_table(name)
    if not present:
        return pl.DataFrame(schema=schema)
    return Lake.load(lake, name, columns=list(schema), **options).cast(schema)


def coverage(frame: pl.DataFrame) -> dict[str, int]:
    """Counts tied to a security, by basis, and the untied ones by flag."""
    counts = {"rows": frame.height, "tied": frame["security_id"].is_not_null().sum()}
    for basis, count in frame.group_by("basis").len().sort("basis").rows():
        counts[f"basis:{basis}"] = count
    for flag, count in frame.explode("flags").drop_nulls("flags").group_by("flags").len().rows():
        counts[f"flag:{flag}"] = count
    return counts


def rederive(lake: Lake, report: Report) -> None:
    """Recompute when the rule or an input changed since the last build."""
    with lake_lock(lake.root):
        present = {row["dataset"] for row in lake.revisions()}
        if not {"cover_pages", "financial_facts"} & present:
            return
        if not derivations.due(lake, "shares_outstanding"):
            return
        frame = compute(lake)
        with lake.write("shares-outstanding") as write:
            if write.replace("shares_outstanding", frame) != frame.height:
                raise ValueError("shares_outstanding: derived rows were rejected")
            derivations.built(write, "shares_outstanding")
            commit = write.commit(message="shares outstanding")
    if commit is not None:
        report.commits.append(commit)
    counted = coverage(frame)
    report.notes.append(
        f"shares outstanding: {counted['tied']:,} of {counted['rows']:,} counts tied to a security"
    )
