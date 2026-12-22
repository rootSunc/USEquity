"""Recompute ``returns`` when what it is derived from changed."""

from __future__ import annotations

import polars as pl
from equitylake_core.lake import Lake
from equitylake_core.lock import lake_lock

from usequity.datasets import returns
from usequity.datasets.returns.spec import DELISTING_RETURN_ESTIMATED, DELISTING_RETURN_MISSING
from usequity.health import Report
from usequity.steps import derivations

#: The actions a delisting return reads.
_TERMINAL = ("cash_merger", "stock_merger", "worthless")


def compute(lake: Lake) -> pl.DataFrame:
    """``returns`` from what the lake stores now."""
    events = _load(lake, "security_events")
    ciks = (
        events.filter(pl.col("event_type") == "delisting")["cik"].drop_nulls().unique().to_list()
        if events.height
        else []
    )
    filings = _load(
        lake,
        "filings",
        columns=["cik", "form", "filed"],
        where=pl.col("cik").is_in(ciks) & (pl.col("form") == "425"),
    )
    return returns.derive(
        Lake.load(lake, "daily_bars", columns=["symbol", "trade_date", "close", "volume"]),
        _load(lake, "adj_factors"),
        Lake.load(lake, "security_attributes"),
        events,
        _load(lake, "corporate_actions", where=pl.col("action_type").is_in(_TERMINAL)),
        filings,
        Lake.load(lake, "securities", columns=["security_id", "asset_type"]),
    )


def _load(lake: Lake, name: str, **options) -> pl.DataFrame:
    with lake.catalog() as catalog:
        present = catalog.has_table(name)
    if present:
        return Lake.load(lake, name, **options)
    spec = lake.registry[name]
    columns = options.get("columns") or list(spec.columns)
    types = {
        "DATE": pl.Date,
        "DOUBLE": pl.Float64,
        "INTEGER": pl.Int32,
        "VARCHAR[]": pl.List(pl.String),
    }
    return pl.DataFrame(schema={c: types.get(spec.columns[c], pl.String) for c in columns})


def coverage(frame: pl.DataFrame) -> dict[str, int]:
    """How many last bars carry a delisting return, by basis, and how many are missing."""
    valued = pl.col("delisting_return").is_not_null()
    ends = frame.filter(valued | pl.col("flags").list.contains(DELISTING_RETURN_MISSING))
    total = ends["delisting_return"].is_not_null().sum()
    estimates = ends.filter(
        valued & pl.col("flags").list.contains(DELISTING_RETURN_ESTIMATED)
    ).height
    counts = {
        "last_bars": ends.height,
        "with_return": total,
        "estimated": estimates,
        "unestimated": total - estimates,
        "missing": ends.height - total,
    }
    for basis, count in ends.group_by("delisting_basis").len().sort("delisting_basis").rows():
        counts[f"basis:{basis}"] = count
    return counts


def rederive(lake: Lake, report: Report) -> None:
    """Recompute when the rule or an input changed since the last build."""
    with lake_lock(lake.root):
        if not derivations.due(lake, "returns"):
            return
        frame = compute(lake)
        with lake.write("returns") as write:
            write.replace("returns", frame)
            derivations.built(write, "returns")
            commit = write.commit(message="returns")
    if commit is not None:
        report.commits.append(commit)
    counted = coverage(frame)
    report.notes.append(
        f"returns: {counted['last_bars']:,} terminal rows, "
        f"{counted['unestimated']:,} unestimated, {counted['estimated']:,} estimated, "
        f"{counted['missing']:,} missing"
    )
