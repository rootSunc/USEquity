"""Rebuild ``filing_events`` and ``earnings_announcements`` when their rule or inputs change."""

from __future__ import annotations

import polars as pl
from equitylake_core.lake import Lake
from equitylake_core.lock import lake_lock

from usequity.datasets import earnings_announcements, filing_events
from usequity.health import Report
from usequity.steps import derivations

_FILING_COLUMNS = ["cik", "accession", "form", "items", "report_date", "filed", "accepted_at"]


def rederive(lake: Lake, report: Report) -> None:
    """Each table again from what the lake holds now, if its rule or an input changed."""
    with lake_lock(lake.root):
        if derivations.due(lake, "filing_events"):
            filings = Lake.load(
                lake,
                "filings",
                columns=_FILING_COLUMNS,
                where=pl.col("form").is_in(filing_events.FORMS),
            )
            _write(lake, report, "filing_events", filing_events.derive(filings))
        if derivations.due(lake, "earnings_announcements"):
            events = Lake.load(lake, "filing_events", where=pl.col("event_type") == "earnings")
            calendar = Lake.load(lake, "trading_calendar")
            found = earnings_announcements.derive(events, calendar)
            _write(lake, report, "earnings_announcements", found)


def _write(lake: Lake, report: Report, dataset: str, frame: pl.DataFrame) -> None:
    with lake.write(dataset.replace("_", "-")) as write:
        if write.replace(dataset, frame) != frame.height:
            raise ValueError(f"{dataset}: derived rows were rejected")
        derivations.built(write, dataset)
        commit = write.commit(message=dataset)
    if commit is not None:
        report.commits.append(commit)
        report.notes.append(f"{dataset}: {frame.height:,} rows")
