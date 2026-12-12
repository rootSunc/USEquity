"""Bring ``cover_pages`` up to date: each SEC Notes package not yet read, oldest first.

A package is downloaded into the lake's staging directory, its cover facts are
read, the zip is deleted, and the rows are written with the package marked
complete, one snapshot per package, so a stopped backfill resumes at the next
one. SEC publishes a new package each month; the listing page is asked once
per run.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory

import polars as pl
from equitylake_core.coverage import attempted
from equitylake_core.lake import Lake
from equitylake_core.lock import lake_lock
from equitylake_core.source import Fetcher, gather

from usequity.datasets.cover_pages import sec as notes
from usequity.health import Report
from usequity.sources import sec

#: Packages read in one run: the backfill is about 20 GB of zips, so a daily
#: update takes it a slice at a time; a month's new package is one.
PER_RUN = 12


def done(lake: Lake) -> set[str]:
    """The packages already read, empty ones included."""
    with lake.catalog() as catalog:
        checks = attempted(catalog, "cover_pages")
    return set(checks.filter(pl.col("outcome") == "complete")["period"].to_list())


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
    listing = gather(fetcher, notes.Listing(), pl.DataFrame({"period": ["write"], "entity": [""]}))
    if listing.failed:
        report.failures.append(f"cover pages: no package listing ({listing.failed[0]})")
        return
    read = done(lake)
    listed = listing.rows["package"].to_list() if "package" in listing.rows.columns else []
    owed = [name for name in listed if name not in read]
    if not owed:
        return
    taken = owed if limit is None else owed[:limit]
    policy = fetcher.policies[sec.NAME]
    parent = lake.root / "staging"
    parent.mkdir(exist_ok=True)
    for name in taken:
        with TemporaryDirectory(prefix="notes-", dir=parent) as temp:
            target = Path(temp) / f"{name}_notes.zip"
            try:
                size = download(policy, notes.PACKAGE_URL.format(name), target)
            except OSError as exc:
                report.failures.append(f"cover pages: {name} not downloaded ({exc})")
                return
            rows = notes.extract(target, name)
        with lake_lock(lake.root), lake.write(f"cover-pages-{name}") as write:
            if rows.height:
                write.put("cover_pages", rows)
            write.complete("cover_pages", [name])
            commit = write.commit(message=f"cover pages {name}")
        if commit is not None:
            report.commits.append(commit)
        progress(f"cover pages {name}: {size / 1e6:,.0f} MB, {rows.height:,} rows")
    left = len(owed) - len(taken)
    report.notes.append(
        f"cover pages: {len(taken)} package(s) read"
        + (f", {left} left for later runs" if left else "")
    )
