"""Expiring old snapshots and deleting the files only they still used.

Every write leaves the files it replaced in place, so that a reader pinned to
an earlier snapshot can still read them; without cleanup they pile up (the
first SEC fill left 87% of the lake's 12.5 GB to files no current snapshot
used). Retention keeps:

* the newest snapshot, and every snapshot of the last ``keep_days``;
* every snapshot held in ``holds.json`` (``usequity upgrade`` holds the lake
  as it found it);
* each dataset's latest-revision snapshot. A refresh's time is read from the
  revision joined to its snapshot; expiring that snapshot made every dataset
  refreshed as a whole look overdue (measured on a clone: 369 of 370
  revisions lost their time). Keeping it costs at most one old snapshot per
  dataset.

Everything else expires. A file is deleted only once it has gone unused for
``grace_hours`` since its snapshot expired, and only while no reader holds
the lake's files; a file no snapshot ever registered (a write that died
before its commit) is deleted after the same grace.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from equitylake_core.holds import held_snapshots
from equitylake_core.lake import Lake
from equitylake_core.lock import LockTimeout, lake_files, lake_lock

from usequity.upgrade import holds

KEEP_DAYS = 7
GRACE_HOURS = 24


@dataclass(frozen=True)
class Retention:
    snapshots: int
    kept: int
    expired: int
    files_deleted: int
    orphans_deleted: int
    skipped: str | None = None


def plan(
    lake: Lake, *, keep_days: int = KEEP_DAYS, now: datetime | None = None
) -> tuple[list[int], set[int]]:
    """Every snapshot, and the ones to keep."""
    moment = now or datetime.now(UTC)
    if keep_days < 0:
        raise ValueError("keep_days must be nonnegative")
    with lake.catalog() as catalog:
        rows = catalog.execute(
            "SELECT snapshot_id, epoch_us(snapshot_time) FROM ducklake_snapshots('lake')"
        ).fetchall()
    latest = {entry["dataset"]: entry["snapshot"] for entry in lake.revisions()}
    every = sorted(int(snapshot) for snapshot, _ in rows)
    since = moment - timedelta(days=keep_days)
    recent = {
        int(snapshot)
        for snapshot, micros in rows
        if datetime.fromtimestamp(micros / 1e6, UTC) >= since
    }
    held = held_snapshots(holds(lake.root).held(moment.date())) & set(every)
    keep = recent | held | set(latest.values()) | ({every[-1]} if every else set())
    return every, keep


def apply(
    lake: Lake,
    *,
    keep_days: int = KEEP_DAYS,
    grace_hours: int = GRACE_HOURS,
    dry_run: bool = False,
    now: datetime | None = None,
) -> Retention:
    if dry_run:
        every, keep = plan(lake, keep_days=keep_days, now=now)
        return Retention(len(every), len(keep), len(set(every) - keep), 0, 0, "dry run")
    try:
        # No commit while snapshots expire, and no reader while files go.
        # lake_lock, not a plain file lock: the writable catalog takes it again
        # in this thread, and only lake_lock lets the same thread hold it twice.
        with lake_lock(lake.root, timeout=0), lake_files(lake.root, shared=False, timeout=0):
            every, keep = plan(lake, keep_days=keep_days, now=now)
            with lake.catalog(read_only=False) as catalog:
                expired, locked = catalog.expire_snapshots(sorted(set(every) - keep))
                files = catalog.cleanup_old_files(grace_hours=grace_hours)
                orphans = catalog.delete_orphaned_files(grace_hours=grace_hours)
    except LockTimeout:
        every, _ = plan(lake, keep_days=keep_days, now=now)
        return Retention(len(every), len(every), 0, 0, 0, "the lake is being written or read")
    skipped = "a reader pinned some snapshots" if locked else None
    return Retention(len(every), len(every) - expired, expired, files, orphans, skipped)
