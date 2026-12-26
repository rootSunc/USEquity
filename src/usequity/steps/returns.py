"""Recompute ``returns`` when what it is derived from changed."""

from __future__ import annotations

import polars as pl
from equitylake_core.lake import Lake
from equitylake_core.lock import lake_lock

from usequity.datasets.returns import batches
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
    return batches.compute(
        Lake.load(lake, "daily_bars", columns=["symbol", "trade_date", "close", "volume"]),
        _load(lake, "adj_factors"),
        Lake.load(lake, "security_attributes"),
        events,
        _load(lake, "corporate_actions", where=pl.col("action_type").is_in(_TERMINAL)),
        filings,
        Lake.load(lake, "securities", columns=["security_id", "asset_type"]),
        otc=_load(lake, "otc_settlements"),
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
        delta = changes(lake, frame)
        with lake.write("returns") as write:
            accepted = (
                write.replace("returns", frame) if delta is None else write.put("returns", delta)
            )
            if accepted != (frame.height if delta is None else delta.height):
                raise ValueError("returns: derived rows were rejected")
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


def changes(lake: Lake, frame: pl.DataFrame) -> pl.DataFrame | None:
    """Compare every column by key, one year at a time, before publishing.

    A rename, correction or terminal event can change any prior year. No
    lookback limit is safe. Avoid restaging unchanged monthly partitions
    on a daily run. A deleted key needs a full replacement.
    """
    if frame.is_empty():
        return None
    with lake.catalog() as catalog:
        if not catalog.has_table("returns"):
            return None
        db = catalog.con
        years = {
            y
            for (y,) in db.execute("SELECT DISTINCT year(trade_date) FROM lake.returns").fetchall()
        }
        changed = []
        keys = ["trade_date", "symbol"]
        values = [c for c in frame.columns if c not in keys]
        for year in frame["trade_date"].dt.year().unique().sort():
            fresh = frame.filter(pl.col("trade_date").dt.year() == year)
            if year not in years:
                changed.append(fresh)
                continue
            years.remove(year)
            old = pl.from_arrow(
                db.sql(
                    "SELECT * FROM lake.returns WHERE trade_date BETWEEN make_date(?,1,1) AND make_date(?,12,31)",
                    params=[year, year],
                ).to_arrow_table()
            )
            if old.equals(fresh):
                continue
            if (
                old.height > fresh.height
                or old.join(fresh.select(keys), on=keys, how="anti").height
            ):
                return None
            delta = (
                fresh.join(
                    old.with_columns(_stored=pl.lit(True)),
                    on=keys,
                    how="left",
                    suffix="_old",
                    validate="1:1",
                )
                .filter(
                    pl.col("_stored").is_null()
                    | pl.any_horizontal(pl.col(c).ne_missing(pl.col(c + "_old")) for c in values)
                )
                .select(frame.columns)
            )
            changed.append(delta)
        if years:
            return None
    return pl.concat(changed) if changed else frame.head(0)
