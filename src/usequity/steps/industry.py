"""Move ``industry_classification`` on to what today's ``issuers`` say."""

from __future__ import annotations

from datetime import datetime

from equitylake_core.lake import Lake
from equitylake_core.lock import lake_lock

from usequity.calendar import EASTERN
from usequity.datasets import industry_classification
from usequity.health import Report, refreshed_label

DATASET = "industry_classification"


def record(lake: Lake, report: Report, now: datetime) -> str | None:
    """Close and open intervals for today; a reason when there is nothing to look at."""
    today = now.astimezone(EASTERN).date()
    with lake_lock(lake.root):
        with lake.catalog() as catalog:
            if not catalog.has_table("issuers"):
                return "no_issuers"
        issuers = Lake.load(lake, "issuers", columns=["cik", "sic", "sic_description"])
        stored = Lake.load(lake, DATASET)
        found = industry_classification.advance(stored, issuers, today)
        with lake.write(f"industry-{today:%Y%m%d}") as write:
            if not found.equals(stored.select(found.columns).sort("cik", "start_date")):
                write.replace(DATASET, found)
            write.empty(DATASET, [refreshed_label(today)])
            commit = write.commit(message="industry classification")
    if commit is not None and commit.rows:
        report.commits.append(commit)
    return None
