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

    before = (lean / upgrade.RECORD).read_text()
    assert main(["--root", str(lean), "upgrade"]) == 0
    assert "owed: core.revision-history" in capsys.readouterr().out
    assert (lean / upgrade.RECORD).read_text() == before  # listing changes nothing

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


def test_an_older_lake_owes_the_repairs_of_stored_rows_until_they_ran(tmp_path):
    from usequity.datasets.daily_bars import closes
    from usequity.steps import identity

    root = tmp_path / "lake"
    try:
        lake = USLake.init(root, REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))
    first, last = date(2018, 11, 1), date(2019, 2, 28)
    days = [first + timedelta(days=n) for n in range((last - first).days + 1)]
    sessions = [d for d in days if d.weekday() < 5 and d != date(2019, 1, 1)]
    held = {"GOLD": sessions, "ABX": [d for d in sessions if d < date(2019, 1, 2)]}
    rows = [(d, s) for s, traded in held.items() for d in traded]
    bars = pl.DataFrame(rows, schema=["trade_date", "symbol"], orient="row").with_columns(
        *(pl.lit(10.0).alias(c) for c in ("open", "high", "low", "close", "last")),
        volume=pl.lit(1000),
        close_basis=pl.lit("last_sale"),
    )
    with lake.write("identity") as write:
        write.put("daily_bars", bars)
        write.put(
            "securities",
            pl.DataFrame(
                {"security_id": ["B"], "symbol": ["GOLD"], "name": ["Barrick Gold"]}
            ).with_columns(asset_type=pl.lit("CS"), active=pl.lit(True)),
        )
        write.put(
            "security_attributes",
            pl.DataFrame(
                {
                    "symbol": ["GOLD"],
                    "security_id": ["B"],
                    "line": ["regular"],
                    "basis": ["directory"],
                    "start_basis": ["unknown"],
                    "status": ["listed"],
                    "asset_type": ["CS"],
                    "start_date": [None],
                },
                schema_overrides={"start_date": pl.Date},
            ),
        )
        write.commit()
    ours = [closes.OUTLIERS, identity.MIGRATION]
    assert [m.id for m in upgrade.owed(root)] == []  # made by this version
    record = json.loads((root / upgrade.RECORD).read_text())
    (root / upgrade.RECORD).write_text(json.dumps({**record, "created_with": "1.0.0"}))
    assert [m.id for m in upgrade.owed(root)] == ours
    done = upgrade.apply(root, "1.1.0")
    assert done["done"] and [m["affected"] > 0 for m in done["migrations"]] == [False, True]
    assert upgrade.owed(root) == []
    spans = lake.load("security_attributes").sort("symbol", "end_date", nulls_last=True)
    assert spans.select("symbol", "end_date").rows() == [
        ("ABX", date(2019, 1, 1)),
        ("GOLD", date(2019, 1, 1)),
        ("GOLD", None),
    ]
    assert identity.migrate(lake, apply=True) == {"affected": 0}
