"""Bring ``institutional_holdings`` and ``institutional_reports`` up to date.

Each Form 13F package SEC lists that the lake has not read is downloaded into
the staging directory, read, deleted, and written with the package marked
complete, one snapshot per package, so a stopped backfill resumes at the next
one. SEC publishes a package every three months; the listing page is asked
once per run.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import polars as pl
from equitylake_core.coverage import label
from equitylake_core.lake import Lake
from equitylake_core.lock import lake_lock
from equitylake_core.source import Fetcher, gather

from usequity.datasets.institutional_holdings import sec as form13f
from usequity.health import Report, completed_files, lost_periods
from usequity.sources import sec

DATASET = "institutional_holdings"
REPORTS = "institutional_reports"
#: Packages read in one run: the backfill is about 4 GB of zips, so a daily
#: update takes it a slice at a time; a new package is one.
PER_RUN = 12


def done(lake: Lake) -> set[str]:
    """The packages already read."""
    return completed_files(lake, DATASET)


def refresh(
    lake: Lake,
    fetcher: Fetcher,
    report: Report,
    *,
    limit: int | None = PER_RUN,
    download: Callable[..., int] | None = None,
    progress: Callable[[str], None] = lambda _line: None,
) -> None:
    """Read the packages SEC lists that the lake has not read, up to *limit* of them."""
    download = download or sec.download
    listing = gather(
        fetcher, form13f.Listing(), pl.DataFrame({"period": ["write"], "entity": [""]})
    )
    if listing.failed:
        report.failures.append(f"institutional holdings: no package listing ({listing.failed[0]})")
        return
    listed = dict(listing.rows.iter_rows()) if "package" in listing.rows.columns else {}
    read = done(lake)
    excluded = lost_periods(lake, DATASET, REPORTS)
    owed = []
    for name in listed:
        if name in read:
            continue
        # A rolling SEC package spans at most two calendar quarters.
        first = form13f.start(name)
        last = datetime.strptime(name.split("-")[1], "%d%b%Y").date() if "-" in name else first
        overlap = excluded & {label("quarter", first), label("quarter", last)}
        if overlap:
            report.notes.append(f"13F: deferred shared package {name} (lost {sorted(overlap)})")
        else:
            owed.append(name)
    if not owed:
        return
    taken = owed if limit is None else owed[:limit]
    policy = fetcher.policies[sec.NAME]
    parent = lake.root / "staging"
    parent.mkdir(exist_ok=True)
    for name in taken:
        with TemporaryDirectory(prefix="form13f-", dir=parent) as temp:
            target = Path(temp) / f"{name}_form13f.zip"
            try:
                size = download(policy, listed[name], target)
            except OSError as exc:
                report.failures.append(f"institutional holdings: {name} not downloaded ({exc})")
                return
            holdings, reports = form13f.extract(target, name)
        with lake_lock(lake.root), lake.write(f"form13f-{name}") as write:
            if holdings.height:
                write.put(DATASET, holdings)
            if reports.height:
                write.put(REPORTS, reports)
            write.complete(DATASET, [name])
            commit = write.commit(message=f"institutional holdings {name}")
        if commit is not None:
            report.commits.append(commit)
        progress(
            f"institutional holdings {name}: {size / 1e6:,.0f} MB, "
            f"{holdings.height:,} holdings, {reports.height:,} reports"
        )
    left = len(owed) - len(taken)
    report.notes.append(
        f"institutional holdings: {len(taken)} package(s) read"
        + (f", {left} left for later runs" if left else "")
    )
