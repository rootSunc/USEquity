"""Bring ``fails_to_deliver`` up to date, and ``security_cusips`` with it.

Each file SEC lists that the lake has not read is downloaded into the staging
directory, read, deleted, and written with the file marked complete. Files are
small (1–2 MB), so a run reads every one it owes, a snapshot per twenty.
``security_cusips`` is derived again when its rule or an input changed.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory

import polars as pl
from equitylake_core.coverage import label
from equitylake_core.lake import Lake
from equitylake_core.lock import lake_lock
from equitylake_core.source import Fetcher, gather

from usequity.datasets import security_cusips
from usequity.datasets.fails_to_deliver import sec as fails
from usequity.health import Report, completed_files, lost_periods
from usequity.sources import sec
from usequity.steps import derivations

DATASET = "fails_to_deliver"
#: Files written per snapshot.
CHUNK = 20


def done(lake: Lake) -> set[str]:
    """The files already read."""
    return completed_files(lake, DATASET)


def refresh(
    lake: Lake,
    fetcher: Fetcher,
    report: Report,
    *,
    limit: int | None = None,
    download: Callable[..., int] | None = None,
    progress: Callable[[str], None] = lambda _line: None,
) -> None:
    """Read the files SEC lists that the lake has not read, up to *limit* of them."""
    download = download or sec.download
    listing = gather(fetcher, fails.Listing(), pl.DataFrame({"period": ["write"], "entity": [""]}))
    if listing.failed:
        report.failures.append(f"fails to deliver: no file listing ({listing.failed[0]})")
        return
    listed = dict(listing.rows.iter_rows()) if "package" in listing.rows.columns else {}
    read = done(lake)
    excluded = lost_periods(lake, DATASET)
    owed = [
        name
        for name in listed
        if name not in read and label("month", fails.ends(name)) not in excluded
    ]
    taken = owed if limit is None else owed[:limit]
    policy = fetcher.policies[sec.NAME]
    parent = lake.root / "staging"
    parent.mkdir(exist_ok=True)
    for start in range(0, len(taken), CHUNK):
        names = taken[start : start + CHUNK]
        frames = []
        with TemporaryDirectory(prefix="fails-", dir=parent) as temp:
            for name in names:
                target = Path(temp) / f"cnsfails{name}.zip"
                try:
                    download(policy, listed[name], target)
                except OSError as exc:
                    report.failures.append(f"fails to deliver: {name} not downloaded ({exc})")
                    names = names[: names.index(name)]
                    break
                frames.append(fails.extract(target, name))
        if names:
            rows = pl.concat(frames) if frames else pl.DataFrame(schema=fails.SCHEMA)
            with lake_lock(lake.root), lake.write(f"fails-{names[0]}") as write:
                if rows.height:
                    write.put(DATASET, rows)
                write.complete(DATASET, names)
                commit = write.commit(message=f"fails to deliver {names[0]}..{names[-1]}")
            if commit is not None:
                report.commits.append(commit)
            progress(f"fails to deliver {names[0]}..{names[-1]}: {rows.height:,} rows")
        if len(names) < len(taken[start : start + CHUNK]):
            return
    if taken:
        report.notes.append(f"fails to deliver: {len(taken)} file(s) read")


def rederive(lake: Lake, report: Report) -> None:
    """``security_cusips`` again from what the lake holds now, if its rule or an input changed."""
    with lake_lock(lake.root):
        if not derivations.due(lake, "security_cusips"):
            return
        since = lake.registry["daily_bars"].coverage.start
        found = security_cusips.derive(
            Lake.load(
                lake,
                DATASET,
                start=since,
                columns=["settlement_date", "cusip", "symbol"],
            ),
            Lake.load(lake, "security_attributes"),
            since,
        )
        with lake.write("security-cusips") as write:
            if write.replace("security_cusips", found) != found.height:
                raise ValueError("security_cusips: derived rows were rejected")
            derivations.built(write, "security_cusips")
            commit = write.commit(message="security_cusips")
        if commit is not None:
            report.commits.append(commit)
            report.notes.append(f"security_cusips: {found.height:,} CUSIPs")
