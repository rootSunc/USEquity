"""Recompute ``valuation_metrics`` when what it is derived from changed."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import polars as pl
from equitylake_core.catalog import ALIAS
from equitylake_core.lake import Lake
from equitylake_core.lock import lake_lock
from equitylake_core.read import load as read_rows

from usequity.datasets.valuation_metrics.derive import (
    SCHEMA,
    _build_pit_fundamentals,
    _derive_sessions,
    prepare_valuation,
)
from usequity.health import Report
from usequity.steps import derivations


def _present(lake: Lake, name: str, schema: dict[str, pl.DataType], **options) -> pl.DataFrame:
    with lake.catalog() as catalog:
        present = catalog.has_table(name)
    if not present:
        return pl.DataFrame(schema=schema)
    return Lake.load(lake, name, columns=list(schema), **options).cast(schema)


def _timeline(lake: Lake, calendar: pl.DataFrame) -> pl.DataFrame:
    """Bound the working set by keeping all vintages of each CIK together."""
    with TemporaryDirectory(prefix="valuation-") as tmp:
        with lake.catalog() as catalog:
            if not all(catalog.has_table(d) for d in ("fundamentals", "filings")):
                return _build_pit_fundamentals(pl.DataFrame(), pl.DataFrame())
            # Each accession is unique within its issuer. Only referenced
            # filings are needed, but no vintage of a fact may be collapsed.
            root = Path(tmp)
            catalog.con.execute("SET threads = 1")
            catalog.con.execute("SET partitioned_write_flush_threshold = 8192")
            catalog.con.execute("SET partitioned_write_max_open_files = 16")
            for name, fields, predicate in [
                (
                    "fundamentals",
                    "cik, accession, item, period_type, period, period_end, filed, value, unit",
                    "item IN ('net_income','revenue','equity') AND unit = 'USD'",
                ),
                ("filings", "cik, accession, accepted_at", "true"),
            ]:
                dst = str(root / name).replace("'", "''")
                catalog.con.execute(
                    f"""COPY (SELECT {fields}, hash(cik) % 32 AS bucket FROM {ALIAS}.{name}
                             WHERE {predicate}) TO '{dst}' (FORMAT parquet, PARTITION_BY (bucket))"""
                )
        pieces = []
        for facts in sorted((root / "fundamentals").glob("bucket=*")):
            filings = root / "filings" / facts.name
            if not filings.is_dir():
                continue
            pieces.append(
                _build_pit_fundamentals(
                    pl.read_parquet(facts, hive_partitioning=False),
                    pl.read_parquet(filings, hive_partitioning=False).with_columns(
                        pl.col("accepted_at").cast(pl.Datetime("us", "UTC"))
                    ),
                    calendar=calendar,
                )
            )
        if not pieces:
            return _build_pit_fundamentals(pl.DataFrame(), pl.DataFrame())
        return pl.concat(pieces).sort("cik", "fund_known")


def _months(lake: Lake, name: str):
    with lake.catalog() as catalog:
        if not catalog.has_table(name):
            return set()
        return {
            day
            for (day,) in catalog.con.execute(
                f"SELECT DISTINCT date_trunc('month', trade_date)::DATE FROM {ALIAS}.{name}"
            ).fetchall()
        }


def _monthly(lake: Lake):
    months = sorted(_months(lake, "daily_bars"))
    if not months:
        return
    calendar = _present(
        lake, "trading_calendar", {"trade_date": pl.Date, "close_at": pl.Datetime("us", "UTC")}
    )
    prepared = prepare_valuation(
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
        _timeline(lake, calendar),
        calendar=calendar,
    )
    if prepared is None:
        return
    with lake.catalog() as catalog:
        for start in months:
            next_month = (start + timedelta(days=32)).replace(day=1)
            end = next_month - timedelta(days=1)
            bars = read_rows(
                catalog,
                lake.registry["daily_bars"],
                start=start,
                end=end,
                columns=["trade_date", "symbol", "close"],
                sort=False,
            )
            yield start, end, _derive_sessions(bars, *prepared)


def compute(lake: Lake) -> pl.DataFrame:
    """Materialize a complete valuation table for callers that require one."""
    frames = [frame for _, _, frame in _monthly(lake)]
    return pl.concat(frames).sort("symbol", "trade_date") if frames else pl.DataFrame(schema=SCHEMA)


def _delta(old: pl.DataFrame, fresh: pl.DataFrame) -> pl.DataFrame | None:
    keys = ["trade_date", "symbol"]
    if old.equals(fresh):
        return fresh.head(0)
    if old.height > fresh.height or old.join(fresh.select(keys), on=keys, how="anti").height:
        return None
    return (
        fresh.join(
            old.with_columns(_stored=pl.lit(True)),
            on=keys,
            how="left",
            suffix="_old",
            validate="1:1",
        )
        .filter(
            pl.col("_stored").is_null()
            | pl.any_horizontal(
                pl.col(c).ne_missing(pl.col(c + "_old")) for c in fresh.columns if c not in keys
            )
        )
        .select(fresh.columns)
    )


def changes(lake: Lake, frame: pl.DataFrame) -> pl.DataFrame | None:
    """Compare by month, retaining replacement semantics for deleted rows."""
    months = _months(lake, "valuation_metrics")
    if not months or frame.is_empty():
        return None
    result = []
    for (start,), fresh in (
        frame.with_columns(pl.col("trade_date").dt.truncate("1mo").alias("_month"))
        .partition_by("_month", as_dict=True, include_key=False)
        .items()
    ):
        end = (start + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        delta = _month_delta(lake, months, start, end, fresh)
        if delta is None:
            return None
        result.append(delta)
    return None if months else pl.concat(result)


def _month_delta(lake, remaining, start, end, fresh, *, catalog=None):
    if start not in remaining:
        return fresh
    remaining.remove(start)
    old = (
        Lake.load(lake, "valuation_metrics", start=start, end=end)
        if catalog is None
        else read_rows(catalog, lake.registry["valuation_metrics"], start=start, end=end)
    )
    return _delta(old, fresh)


def _publish_months(lake: Lake, root: Path):
    # Stage full months as well as deltas. A late deletion can require a
    # replacement, including months which compared equal earlier in the pass.
    remaining = _months(lake, "valuation_metrics")
    replace = not remaining
    count = 0
    with lake.catalog() as catalog:
        for start, end, fresh in _monthly(lake):
            count += fresh.height
            if fresh.height:
                fresh.write_parquet(root / f"full-{start}.parquet")
            if not replace:
                delta = _month_delta(lake, remaining, start, end, fresh, catalog=catalog)
                if delta is None:
                    replace = True
                elif delta.height:
                    delta.write_parquet(root / f"delta-{start}.parquet")
    replace = replace or bool(remaining) or not count
    files = sorted(root.glob("full-*.parquet" if replace else "delta-*.parquet"))
    with lake.write("valuation-metrics") as write:
        for i, path in enumerate(files or [None]):
            frame = pl.read_parquet(path) if path else pl.DataFrame(schema=SCHEMA)
            take = write.replace if replace and i == 0 else write.put
            if take("valuation_metrics", frame) != frame.height:
                raise ValueError("valuation_metrics: derived rows were rejected")
        derivations.built(write, "valuation_metrics")
        return count, write.commit(message="valuation metrics")


def rederive(lake: Lake, report: Report) -> None:
    """Recompute when the rule or an input changed since the last build."""
    with lake_lock(lake.root):
        present = {row["dataset"] for row in lake.revisions()}
        if not {"shares_outstanding", "fundamentals"} & present:
            return
        if not derivations.due(lake, "valuation_metrics"):
            return
        with TemporaryDirectory(prefix="valuation-stage-") as tmp:
            count, commit = _publish_months(lake, Path(tmp))
    if commit is not None:
        report.commits.append(commit)
    report.notes.append(f"valuation metrics: {count:,} symbol-session rows derived")
