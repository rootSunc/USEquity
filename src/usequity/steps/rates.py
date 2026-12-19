"""Refresh ``treasury_rates``: the current year's curve, every year the first time."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

import polars as pl
from equitylake_core.lake import Lake
from equitylake_core.lock import lake_lock
from equitylake_core.source import Fetcher, gather

from usequity.datasets.treasury_rates.treasury import FIRST_YEAR, YieldCurve
from usequity.health import Report, refreshed_label
from usequity.sources.treasury import NAME

DATASET = "treasury_rates"


def refresh(
    lake: Lake,
    fetcher: Fetcher,
    report: Report,
    now: datetime,
    progress: Callable[[str], None] = lambda _line: None,
) -> None:
    """Ask for each year from the last stored day's (from 1990 on an empty table) to *now*'s.

    The Treasury revises a day now and then, so the whole year is asked and
    written again; rows that did not change make no new revision.
    """
    last = next((item.last for item in lake.summary() if item.dataset == DATASET), None)
    first = FIRST_YEAR if last is None else int(str(last)[:4])
    asked = pl.DataFrame(
        {"period": [refreshed_label(now.date())], "entity": [""]},
        schema={"period": pl.String, "entity": pl.String},
    )
    try:
        gathered = gather(fetcher, YieldCurve(first, now.year), asked)
    except ValueError as exc:  # a file in a shape the parser does not know
        report.failures.append(f"treasury rates: not refreshed ({exc})")
        return
    if gathered.failed:
        report.failures.append(f"treasury rates: not refreshed ({gathered.failed[0]})")
        return
    found = gathered.rows.with_columns(source=pl.lit(NAME))
    with lake_lock(lake.root), lake.write(f"treasury-{now:%Y%m%d}") as write:
        write.put(DATASET, found)
        write.empty(DATASET, [refreshed_label(now.date())])
        commit = write.commit(message="treasury rates")
    if commit is not None:
        report.commits.append(commit)
    progress(f"treasury rates: {found['rate_date'].n_unique():,} days from {first}")
