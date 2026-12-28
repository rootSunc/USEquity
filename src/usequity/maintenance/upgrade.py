"""Bringing a lake to the format this version of the engine writes.

A write refuses a lake that owes a format migration; ``useq upgrade``
lists what it owes, and with ``--apply`` holds the latest snapshot (so the
lake as it was stays readable), copies the catalog into
``backups/upgrade-<time>``, runs the migrations and records each in
``lake.json``. Columns the engine adds are not migrations: a write adds them.
"""

from __future__ import annotations

from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

from equitylake_core import upgrade as core
from equitylake_core.catalog import CATALOG_FILE
from equitylake_core.holds import HoldStore
from equitylake_core.lake import Lake

from usequity import health
from usequity.datasets.corporate_actions import classes
from usequity.datasets.daily_bars import closes
from usequity.datasets.securities import attributes, rekey
from usequity.maintenance import shared_names
from usequity.market import REGISTRY
from usequity.steps import identity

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
    root = Path(root)
    return (
        *core.format_migrations(root, REGISTRY),
        # First of the market's own: the migrations below read the shared names.
        core.Migration(
            id=shared_names.MIGRATION,
            title="Rename columns to the names both markets use; volume is a whole number",
            run=lambda apply: shared_names.migrate(Lake(root, REGISTRY), apply=apply),
            needed=lambda: _has_lake(root) and shared_names.owes_names(Lake(root, REGISTRY)),
        ),
        core.Migration(
            id="run-log-table",
            title="Move logs/runs.jsonl into the run table, logs/runs.sqlite",
            run=partial(health.import_run_log, root),
            needed=(root / health.RUN_LOG).is_file,
        ),
        core.Migration(
            id=closes.MIGRATION,
            title="Close daily bars on the official close; keep the last sale in `last`",
            run=lambda apply: closes.migrate(Lake(root, REGISTRY), apply=apply),
            needed=lambda: _has_lake(root) and closes.owes_closes(Lake(root, REGISTRY)),
        ),
        core.Migration(
            id=attributes.MIGRATION,
            title="Replace symbol_history with security_attributes; an unknown start is empty",
            run=lambda apply: attributes.migrate(Lake(root, REGISTRY), apply=apply),
            needed=lambda: _has_lake(root) and attributes.owes_attributes(Lake(root, REGISTRY)),
        ),
        core.Migration(
            id=attributes.LINES,
            title="Give when-issued tickers to the security they traded before its issue",
            run=lambda apply: attributes.migrate_lines(Lake(root, REGISTRY), apply=apply),
            needed=lambda: _has_lake(root) and attributes.owes_lines(Lake(root, REGISTRY)),
        ),
        core.Migration(
            id=classes.MIGRATION,
            title="Name reverse splits and regular or special dividends; split price and share factors",
            run=lambda apply: classes.migrate(Lake(root, REGISTRY), apply=apply),
            needed=lambda: _has_lake(root) and classes.owes_classes(Lake(root, REGISTRY)),
        ),
        core.Migration(
            id=rekey.MIGRATION,
            title="Call securities without a FIGI by a hash of their first ticker and start",
            run=lambda apply: rekey.migrate(Lake(root, REGISTRY), apply=apply),
            needed=lambda: _has_lake(root) and rekey.owes_ids(Lake(root, REGISTRY)),
        ),
        # Repairs of rows an earlier release wrote, owed until recorded: a sync goes on without.
        core.Migration(
            id=closes.OUTLIERS,
            title="Close daily bars on the last sale where the official close is an error",
            run=lambda apply: closes.repair_outliers(Lake(root, REGISTRY), apply=apply),
            introduced_in="1.1.0",
        ),
        core.Migration(
            id=identity.MIGRATION,
            title="Split tickers another company took over; start new tickers on their first session",
            run=lambda apply: identity.migrate(Lake(root, REGISTRY), apply=apply),
            introduced_in="1.1.0",
        ),
    )


def _has_lake(root: Path) -> bool:
    return (root / CATALOG_FILE).is_file()


def record_creation(root: Path, version: str) -> None:
    """Say in ``lake.json`` that *version* made this lake, if it has no record yet."""
    path = Path(root) / RECORD
    if not core.read_record(path):
        core.write_record(path, {"created_with": version})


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
