"""Refresh ``macro_indicators`` from public FRED CSVs."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta

import polars as pl
from equitylake_core.lake import Lake
from equitylake_core.lock import lake_lock
from equitylake_core.source import Fetcher, gather

from usequity.datasets.macro_indicators.fred import MacroSeries
from usequity.datasets.macro_indicators.spec import SERIES
from usequity.health import Report, refreshed_label
from usequity.sources.fred import NAME

DATASET = "macro_indicators"
#: Re-read recent days on incremental refreshes to pick up FRED revisions.
REVISION_LOOKBACK = timedelta(days=45)


def _series_since(lake: Lake) -> dict[str, date | None]:
    with lake.catalog() as catalog:
        if not catalog.has_table(DATASET):
            return {sid: None for sid, _ in SERIES}
    stored = Lake.load(lake, DATASET, columns=["series_id", "obs_date"])
    if stored.is_empty():
        return {sid: None for sid, _ in SERIES}
    latest = {
        str(sid): last
        for sid, last in stored.group_by("series_id").agg(pl.col("obs_date").max()).iter_rows()
        if last is not None
    }
    return {sid: (latest[sid] - REVISION_LOOKBACK if sid in latest else None) for sid, _ in SERIES}


def refresh(
    lake: Lake,
    fetcher: Fetcher,
    report: Report,
    now: datetime,
    progress: Callable[[str], None] = lambda _line: None,
) -> None:
    """Fetch full history on an empty table, or recent revisions since each series' last day."""
    since = _series_since(lake)
    asked = pl.DataFrame(
        {"period": [refreshed_label(now.date())], "entity": [""]},
        schema={"period": pl.String, "entity": pl.String},
    )
    try:
        gathered = gather(fetcher, MacroSeries(SERIES, since=since), asked)
    except ValueError as exc:
        report.failures.append(f"macro indicators: not refreshed ({exc})")
        return
    if gathered.failed:
        report.failures.append(f"macro indicators: not refreshed ({gathered.failed[0]})")
        return
    found = gathered.rows.with_columns(source=pl.lit(NAME))
    with lake_lock(lake.root), lake.write(f"fred-{now:%Y%m%d}") as write:
        if not found.is_empty():
            write.put(DATASET, found)
        write.empty(DATASET, [refreshed_label(now.date())])
        commit = write.commit(message="macro indicators")
    if commit is not None:
        report.commits.append(commit)
    days = found["obs_date"].n_unique() if not found.is_empty() else 0
    progress(f"macro indicators: {days:,} days across {len(SERIES)} series")
