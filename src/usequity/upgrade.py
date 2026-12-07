"""Bringing a lake to the format this version of the engine writes.

A write refuses a lake that owes a format migration; ``usequity upgrade``
lists what it owes, and with ``--apply`` holds the latest snapshot (so the
lake as it was stays readable), copies the catalog into
``backups/upgrade-<time>``, runs the migrations and records each in
``lake.json``. Columns the engine adds are not migrations: a write adds them.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from equitylake_core import upgrade as core
from equitylake_core.holds import HoldStore

#: What the lake has been through: its format, the version that made it, its migrations.
RECORD = "lake.json"
#: Snapshots and revisions retention must keep, with why and until when.
HOLDS = "holds.json"
#: Where ``--apply`` copies the catalog before migrating.
BACKUPS = "backups"


def holds(root: Path) -> HoldStore:
    return HoldStore(Path(root) / HOLDS)


def migrations(root: Path) -> tuple[core.Migration, ...]:
    """Every migration this version knows, in the order they apply."""
    return core.format_migrations(root)


def owed(root: Path) -> list[core.Migration]:
    return core.owed(core.read_record(Path(root) / RECORD), migrations(root))


def apply(root: Path, version: str) -> dict[str, Any]:
    root = Path(root)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return core.upgrade(
        root,
        migrations(root),
        record_path=root / RECORD,
        version=version,
        backup_to=root / BACKUPS / f"upgrade-{stamp}",
        hold=lambda name, reason: holds(root).hold(name, reason),
    )
