"""Recompute ``valuation_metrics`` when what it is derived from changed."""

from __future__ import annotations

import polars as pl
from equitylake_core.catalog import ALIAS
from equitylake_core.lake import Lake
from equitylake_core.lock import lake_lock

from usequity.datasets import valuation_metrics
from usequity.health import Report
from usequity.steps import derivations


def _present(lake: Lake, name: str, schema: dict[str, pl.DataType], **options) -> pl.DataFrame:
    with lake.catalog() as catalog:
        present = catalog.has_table(name)
    if not present:
        return pl.DataFrame(schema=schema)
    return Lake.load(lake, name, columns=list(schema), **options).cast(schema)


def _raw_fundamentals(lake: Lake) -> pl.DataFrame:
    """Read every historical filing vintage of ``fundamentals`` without latest-fact collapse."""
    schema = {
        "cik": pl.String,
        "accession": pl.String,
        "item": pl.String,
        "period_type": pl.String,
        "period": pl.String,
        "period_end": pl.Date,
        "filed": pl.Date,
        "value": pl.Float64,
        "unit": pl.String,
    }
    with lake.catalog() as catalog:
        if not catalog.has_table("fundamentals"):
            return pl.DataFrame(schema=schema)
        arrow = catalog.con.sql(
            f"SELECT cik, accession, item, period_type, period, period_end, filed, value, unit "
            f"FROM {ALIAS}.fundamentals "
            f"WHERE item IN ('net_income', 'revenue', 'equity') AND unit = 'USD'"
        ).to_arrow_table()
    return pl.from_arrow(arrow).cast(schema)


def compute(lake: Lake) -> pl.DataFrame:
    """``valuation_metrics`` from what the lake stores now."""
    return valuation_metrics.derive(
        _present(
            lake,
            "daily_bars",
            {"trade_date": pl.Date, "symbol": pl.String, "close": pl.Float64},
        ),
        _present(
            lake,
            "adj_factors",
            {
                "ex_date": pl.Date,
                "symbol": pl.String,
                "share_factor": pl.Float64,
                "flags": pl.List(pl.String),
            },
            where=pl.col("share_factor") != 1,
        ),
        _present(
            lake,
            "securities",
            {"security_id": pl.String, "cik": pl.String, "asset_type": pl.String},
        ),
        _present(
            lake,
            "security_attributes",
            {
                "symbol": pl.String,
                "security_id": pl.String,
                "start_date": pl.Date,
                "end_date": pl.Date,
                "line": pl.String,
            },
        ),
        _present(
            lake,
            "shares_outstanding",
            {
                "cik": pl.String,
                "accession": pl.String,
                "filed": pl.Date,
                "accepted_at": pl.Datetime("us", "UTC"),
                "share_class": pl.String,
                "as_of_date": pl.Date,
                "shares": pl.Float64,
                "shares_per_security": pl.Float64,
                "security_id": pl.String,
                "flags": pl.List(pl.String),
            },
        ),
        _raw_fundamentals(lake),
        _present(
            lake,
            "filings",
            {
                "cik": pl.String,
                "accession": pl.String,
                "accepted_at": pl.Datetime("us", "UTC"),
            },
        ),
    )


def changes(lake: Lake, frame: pl.DataFrame) -> pl.DataFrame | None:
    """Year-by-year diff so unchanged monthly partitions are not rewritten on daily runs."""
    if frame.is_empty():
        return None
    with lake.catalog() as catalog:
        if not catalog.has_table("valuation_metrics"):
            return None
        db = catalog.con
        years = {
            y
            for (y,) in db.execute(
                "SELECT DISTINCT year(trade_date) FROM lake.valuation_metrics"
            ).fetchall()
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
                    "SELECT * FROM lake.valuation_metrics "
                    "WHERE trade_date BETWEEN make_date(?,1,1) AND make_date(?,12,31)",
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


def rederive(lake: Lake, report: Report) -> None:
    """Recompute when the rule or an input changed since the last build."""
    with lake_lock(lake.root):
        present = {row["dataset"] for row in lake.revisions()}
        if not {"shares_outstanding", "fundamentals"} & present:
            return
        if not derivations.due(lake, "valuation_metrics"):
            return
        frame = compute(lake)
        delta = changes(lake, frame)
        with lake.write("valuation-metrics") as write:
            accepted = (
                write.replace("valuation_metrics", frame)
                if delta is None
                else write.put("valuation_metrics", delta)
            )
            if accepted != (frame.height if delta is None else delta.height):
                raise ValueError("valuation_metrics: derived rows were rejected")
            derivations.built(write, "valuation_metrics")
            commit = write.commit(message="valuation metrics")
    if commit is not None:
        report.commits.append(commit)
    report.notes.append(f"valuation metrics: {frame.height:,} symbol-session rows derived")
