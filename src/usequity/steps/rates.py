"""Refresh ``treasury_rates``: the current year's curve, every year the first time."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta

import polars as pl
from equitylake_core.lake import Lake
from equitylake_core.lock import lake_lock
from equitylake_core.source import Fetcher, gather

from usequity.calendar import sessions
from usequity.datasets.treasury_rates.treasury import FIRST_YEAR, YieldCurve, year_request
from usequity.health import Report, refreshed_label
from usequity.sources.treasury import NAME

DATASET = "treasury_rates"

#: How long after the year's first session closes its file is expected.
NEW_YEAR_FILE = timedelta(hours=12)


def _file_expected(year: int, now: datetime) -> bool:
    """Whether *year*'s file should exist: the Treasury starts it with the first day's curve."""
    opening = sessions(date(year, 1, 1), date(year, 1, 15))[0]
    return now >= opening.close_at + NEW_YEAR_FILE


def refresh(
    lake: Lake,
    fetcher: Fetcher,
    report: Report,
    now: datetime,
    progress: Callable[[str], None] = lambda _line: None,
) -> None:
    """Ask for each year from the last stored day's (from 1990 on an empty table) to *now*'s.

    The Treasury revises a day now and then, so the whole year is asked and
    written again; rows that did not change make no new revision. A new year has
    no file (404) until its first day is published: the earlier years are still
    written, and it is a failure only once the file is overdue.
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
    missing = [
        exc
        for exc in gathered.failed
        if exc.status == 404 and now.year > first and exc.request == year_request(now.year)
    ]
    if len(gathered.failed) > len(missing):
        failed = next(exc for exc in gathered.failed if exc not in missing)
        report.failures.append(f"treasury rates: not refreshed ({failed})")
        return
    overdue = bool(missing) and _file_expected(now.year, now)
    if overdue:
        report.failures.append(f"treasury rates: no {now.year} file ({missing[0]})")
    elif missing:
        report.notes.append(f"treasury rates: the {now.year} file is not published yet")
    found = gathered.rows.with_columns(source=pl.lit(NAME))
    with lake_lock(lake.root), lake.write(f"treasury-{now:%Y%m%d}") as write:
        write.put(DATASET, found)
        if not overdue:
            write.empty(DATASET, [refreshed_label(now.date())])
        commit = write.commit(message="treasury rates")
    if commit is not None:
        report.commits.append(commit)
    progress(f"treasury rates: {found['rate_date'].n_unique():,} days from {first}")
