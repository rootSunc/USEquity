"""An engine format change waits for ``useq upgrade --apply``, which keeps the lake as it was."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, time, timedelta

import polars as pl
import pytest
from equitylake_core.catalog import Catalog
from equitylake_core.extensions import ExtensionUnavailableError
from equitylake_core.records import REVISIONS_TABLE, LakeMigrationRequired
from equitylake_core.retention import plan_retention

from usequity import REGISTRY, USLake
from usequity.cli import main
from usequity.maintenance import retention, upgrade


def _calendar(days: int = 1) -> pl.DataFrame:
    sessions = [date(2024, 1, 2) + timedelta(days=n) for n in range(days)]
    return pl.DataFrame(
        {
            "trade_date": sessions,
            "open_at": [datetime.combine(d, time(14, 30), UTC) for d in sessions],
            "close_at": [datetime.combine(d, time(21), UTC) for d in sessions],
            "early_close": [False] * days,
        }
    )


@pytest.fixture
def lean(tmp_path):
    """A lake whose revision records have the engine's earlier shape (no revision ids)."""
    root = tmp_path / "lake"
    try:
        USLake.init(root, REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))
    with Catalog(root) as catalog:
        catalog.execute(f"DROP TABLE {REVISIONS_TABLE}")
        catalog.execute(
            f"CREATE TABLE {REVISIONS_TABLE} (dataset VARCHAR, run VARCHAR, partitions VARCHAR, "
            "rows BIGINT, rows_digest VARCHAR, digest_algorithm VARCHAR, rejected BIGINT)"
        )
        catalog.execute(
            f"INSERT INTO {REVISIONS_TABLE} VALUES ('trading_calendar', 'a', '', 1, 'd', 'alg', 0)"
        )
    return root


def test_a_write_points_to_the_upgrade_and_the_upgrade_lets_it_go_on(lean, capsys):
    lake = USLake(lean, REGISTRY)
    with pytest.raises(LakeMigrationRequired, match="useq upgrade --apply"):
        with lake.write() as write:
            write.put("trading_calendar", _calendar())
            write.commit()

    assert main(["--root", str(lean), "upgrade"]) == 0
    assert "owed: core.revision-history" in capsys.readouterr().out
    assert not (lean / upgrade.RECORD).exists()  # listing changes nothing

    assert main(["--root", str(lean), "upgrade", "--apply"]) == 0
    out = capsys.readouterr().out
    assert "core.revision-history: 1 row(s)" in out
    held = upgrade.holds(lean).held()
    assert len(held) == 1 and next(iter(held)).startswith("snapshot/")
    record = json.loads((lean / upgrade.RECORD).read_text())
    assert record["migrations"]["core.revision-history"]["affected"] == 1
    assert len(list((lean / upgrade.BACKUPS).iterdir())) == 1

    with lake.write() as write:
        write.put("trading_calendar", _calendar())
        write.commit()
    assert main(["--root", str(lean), "upgrade"]) == 0
    assert "owes no migration" in capsys.readouterr().out


def test_retention_keeps_the_snapshot_an_upgrade_held(lean):
    assert main(["--root", str(lean), "upgrade", "--apply"]) == 0
    (held,) = upgrade.holds(lean).held()
    snapshot = int(held.split("/")[1])
    lake = USLake(lean, REGISTRY)
    for days in (1, 2, 3):
        with lake.write() as write:
            write.put("trading_calendar", _calendar(days))
            write.commit()

    later = datetime.now(UTC) + timedelta(days=30)

    def kept():
        with lake.catalog() as catalog:
            held = upgrade.holds(lean).held(later.date())
            return plan_retention(
                catalog, keep=retention.KEEP, held=held, keep_days=7, now=later.timestamp()
            ).keep

    assert snapshot in kept()
    retention.apply(lake, keep_days=7, grace_hours=0, now=later)
    lake.load("trading_calendar", snapshot=snapshot)  # its files are still there

    upgrade.holds(lean).release(held)
    assert snapshot not in kept()
