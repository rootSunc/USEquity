"""Expiring old snapshots and deleting the files only they still used.

Every write leaves the files it replaced in place, so that a reader pinned to
an earlier snapshot can still read them; without cleanup they pile up (the
first SEC fill left 87% of the lake's 12.5 GB to files no current snapshot
used). The rule is the core's (``equitylake_core.retention``), by revision:
of every dataset, its ``keep`` newest revisions that were current within the
last ``keep_days`` days, and whatever ``holds.json`` holds (``useq
upgrade`` holds the lake as it found it). A kept revision is read from the
newest kept snapshot that still has its rows, so a dataset that seldom
changes does not hold an old snapshot, and every other table's old files
with it. The snapshot the session release names stays until the next release.
Everything else expires.

A file is deleted only once it has gone unused for the core's grace period
since its snapshot expired, and only while no reader holds the lake's files;
a file no snapshot ever registered (a write that died before its commit) is
deleted after the same grace.
"""

from __future__ import annotations

from contextlib import ExitStack
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.util import find_spec
from pathlib import Path

from equitylake_core.lake import Lake
from equitylake_core.lock import LockTimeout, lake_files, lake_lock
from equitylake_core.retention import FILE_GRACE_HOURS, apply_retention, delete_orphans

from usequity.config import RELEASE_FILE
from usequity.maintenance.upgrade import holds

#: Revisions kept of each dataset, and for how many days after they stopped being current.
KEEP = 5
KEEP_DAYS = 7


@dataclass(frozen=True)
class Retention:
    snapshots: int
    kept: int
    expired: int
    files_deleted: int
    orphans_deleted: int
    skipped: str | None = None
    #: Bytes of data files no kept snapshot uses (deleted once past the grace).
    bytes_freed: int | None = None


def _released(root: Path) -> set[str]:
    """The snapshot the current release names. Read it under the lake lock."""
    # Core 0.5 has the release format. On 0.4 there is no release to protect.
    if find_spec("equitylake_core.release") is None:
        return set()
    from equitylake_core.release import released_objects

    return released_objects(Path(root) / RELEASE_FILE)


def apply(
    lake: Lake,
    *,
    keep: int = KEEP,
    keep_days: int = KEEP_DAYS,
    grace_hours: int = FILE_GRACE_HOURS,
    dry_run: bool = False,
    now: datetime | None = None,
) -> Retention:
    """Expire what retention does not keep and delete the files no snapshot uses any more."""
    moment = now or datetime.now(UTC)

    def options() -> dict:
        held = set(holds(lake.root).held(moment.date())) | _released(lake.root)
        return dict(keep=keep, held=held, keep_days=keep_days, grace_hours=grace_hours)

    if dry_run:
        with lake.catalog() as catalog:
            plan = apply_retention(catalog, **options(), now=moment.timestamp())
        every = plan.snapshots_kept + plan.snapshots_expired
        return Retention(
            every, plan.snapshots_kept, plan.snapshots_expired, 0, 0, "dry run", plan.bytes_freed
        )
    try:
        # No commit while snapshots expire. lake_lock, not a plain file lock: the
        # writable catalog takes it again in this thread, which only it allows.
        with lake_lock(lake.root, timeout=0), lake.catalog(read_only=False) as catalog:
            done = apply_retention(catalog, **options(), apply=True, now=moment.timestamp())
            orphans = 0
            if done.applied:
                with ExitStack() as readers:
                    try:
                        readers.enter_context(lake_files(lake.root, shared=False, timeout=0))
                    except LockTimeout:
                        pass  # a reader started after the expiry: orphans wait for next time
                    else:
                        orphans = delete_orphans(catalog, grace_hours=grace_hours)
    except LockTimeout:
        done = None
    if done is None or not done.applied:
        with lake.catalog() as catalog:
            every = len(catalog.execute("SELECT 1 FROM ducklake_snapshots('lake')").fetchall())
        why = "the lake is being written" if done is None else "the lake is being read"
        return Retention(every, every, 0, 0, 0, why)
    skipped = "a reader pinned some snapshots" if done.active_readers else None
    return Retention(
        done.snapshots_kept + done.snapshots_expired,
        done.snapshots_kept,
        done.snapshots_expired,
        done.files_deleted,
        orphans,
        skipped,
        done.bytes_freed,
    )
