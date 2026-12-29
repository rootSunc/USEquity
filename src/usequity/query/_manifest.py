"""Version 1 session manifests for lakes running on EquityLake Core 0.4."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from datetime import UTC, date, datetime
from pathlib import Path

from equitylake_core.files import write_json_atomic
from equitylake_core.lake import Lake
from equitylake_core.lock import lake_lock


def _digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:24]


def _lake_id(root: Path) -> str:
    record = root / "lake.json"
    if record.is_file():
        declared = json.loads(record.read_text(encoding="utf-8")).get("lake_id")
        if isinstance(declared, str) and declared.strip():
            return declared
    return "us-path-" + _digest(str(root.resolve()))


def build_release(
    lake: Lake,
    *,
    root: Path,
    market: str,
    session: date,
    snapshot: int,
    required: Iterable[str],
    issues: Iterable[str],
    now: datetime,
) -> dict:
    """Keep the last revision of each required dataset at the checked snapshot."""
    names = set(required)
    if market != "us" or not names or now.utcoffset() is None:
        raise ValueError("expected US datasets and a timezone-aware publication time")
    revisions = {}
    # Lake.revisions() is ordered from oldest to newest.
    for row in lake.revisions():
        at = row["snapshot"]
        if row["dataset"] in names and at is not None and at <= snapshot:
            revisions[row["dataset"]] = row["revision_id"] or f"snapshot:{at}"
    problems = set(issues)
    problems.update(f"missing revision: {name}" for name in names.difference(revisions))
    data = {
        "schema_version": 1,
        "market": market,
        "lake_id": _lake_id(root),
        "session_date": session.isoformat(),
        "snapshot": snapshot,
        "revisions": revisions,
        "datasets_updated": sorted(revisions),
        "quality_gate_ok": not problems,
        "quality_issues": sorted(problems),
    }
    data["release_id"] = "us-" + _digest(data)
    data["published_at_utc"] = now.astimezone(UTC).isoformat()
    return data


def publish_release(lake: Lake, root: Path, payload: dict) -> Path:
    """Atomically publish a checked snapshot, preserving the first timestamp on retries."""
    target = root / "meta" / "latest_release.json"
    with lake_lock(lake.root):
        if target.is_symlink() or target.parent.is_symlink():
            raise ValueError("unsafe release manifest path")
        if root.resolve() != lake.root.resolve() or _lake_id(root) != payload["lake_id"]:
            raise ValueError("release belongs to another lake")
        if lake.snapshot() != payload["snapshot"]:
            raise ValueError("snapshot changed during release checks")
        if target.is_file():
            old = json.loads(target.read_text(encoding="utf-8"))
            if old.get("session_date", "") > payload["session_date"]:
                raise ValueError("release date would move backwards")
            if old == dict(payload, published_at_utc=old.get("published_at_utc")):
                return target
        return write_json_atomic(target, payload, sort_keys=True, indent=2)
