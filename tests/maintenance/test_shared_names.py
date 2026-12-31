"""Columns carry the names both markets use; an older lake is renamed by upgrade."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import polars as pl
import pytest
from equitylake_core.concepts import check
from equitylake_core.extensions import ExtensionUnavailableError
from equitylake_core.lake import Lake
from equitylake_core.spec import Registry

from usequity import REGISTRY
from usequity.maintenance import shared_names, upgrade


def test_the_registry_uses_the_shared_column_names():
    allowed = {"macro_indicators.series_id": "public field older than the shared name"}
    assert check(REGISTRY, allowed) == []


def _old(name: str, renamed: dict[str, str], retyped: dict[str, str] | None = None):
    spec = REGISTRY[name]

    def old(column: str) -> str:
        return renamed.get(column, column)

    return replace(
        spec,
        columns={old(c): (retyped or {}).get(c, kind) for c, kind in spec.columns.items()},
        key=tuple(old(c) for c in spec.key),
        time=None if spec.time is None else old(spec.time),
        sort=tuple(old(c) for c in spec.sort),
        order=tuple(old(c) for c in spec.order),
        rules=(),
    )


OLD = Registry(
    [
        _old("daily_bars", {"trade_date": "date"}, {"volume": "DOUBLE"}),
        _old("security_events", {"event_date": "date", "event_type": "event"}),
        *(spec for spec in REGISTRY if spec.name not in {"daily_bars", "security_events"}),
    ]
)
BARS = pl.DataFrame(
    {
        "date": [date(2024, 1, 2), date(2024, 2, 1)],
        "symbol": ["A", "A"],
        "close": [10.0, 11.0],
        "volume": [1200.0, 0.0],
        "source": ["alpaca", "alpaca"],
    }
)
EVENTS = pl.DataFrame(
    {
        "security_id": ["S1"],
        "date": [date(2023, 4, 28)],
        "event": ["listing"],
        "symbol": ["A"],
    }
)


@pytest.fixture
def old_lake(tmp_path):
    root = tmp_path / "lake"
    try:
        lake = Lake.init(root, OLD)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))
    with lake.write() as write:
        write.put("daily_bars", BARS)
        write.put("security_events", EVENTS)
        write.commit()
    return root


def test_upgrade_writes_an_older_lake_again_under_the_shared_names(old_lake):
    assert shared_names.MIGRATION in [m.id for m in upgrade.owed(old_lake)]
    report = shared_names.migrate(Lake(old_lake, REGISTRY), apply=False)
    assert report == {"affected": 3, "daily_bars": 2, "security_events": 1}
    upgrade.apply(old_lake, "0.0.0")
    assert shared_names.MIGRATION not in [m.id for m in upgrade.owed(old_lake)]
    lake = Lake(old_lake, REGISTRY)
    bars = lake.load("daily_bars", columns=["trade_date", "symbol", "close", "volume"])
    assert bars.schema["volume"] == pl.Int64
    assert bars.sort("trade_date").rows() == [
        (date(2024, 1, 2), "A", 10.0, 1200),
        (date(2024, 2, 1), "A", 11.0, 0),
    ]
    events = lake.load("security_events", columns=["security_id", "event_date", "event_type"])
    assert events.rows() == [("S1", date(2023, 4, 28), "listing")]


def test_a_fractional_volume_stops_the_rename_before_it_writes(old_lake):
    with Lake(old_lake, OLD).write() as write:
        write.put("daily_bars", BARS.head(1).with_columns(volume=pl.lit(0.5)))
        write.commit()
    with pytest.raises(ValueError, match="volume is not whole"):
        shared_names.migrate(Lake(old_lake, REGISTRY), apply=True)
    assert shared_names.owes_names(Lake(old_lake, REGISTRY))


def test_legacy_action_classes_survive_column_rename_before_factor_upgrade(tmp_path):
    old = _old("corporate_actions", {"action_type": "action"})
    lake = Lake.init(tmp_path / "actions", Registry([old]))
    rows = pl.DataFrame(
        {
            "ex_date": [date(2019, 2, 6)] * 3,
            "symbol": ["PULM", "AAA", "BBB"],
            "action": ["split", "dividend", "split"],
            "kind": ["split", "CD", "split"],
            "seq": [0] * 3,
            "split_from": [10.0, None, 1.0],
            "split_to": [1.0, None, 3.0],
            "cash": [None, 0.25, None],
            "source": ["massive"] * 3,
        }
    )
    with lake.write() as write:
        assert write.put("corporate_actions", rows) == 3
        write.commit()
    current = Lake(lake.root, REGISTRY)
    assert shared_names.migrate(current, apply=True)["corporate_actions"] == 3
    stored = current.load("corporate_actions").sort("symbol")
    assert stored.select("symbol", "action_type", "kind").rows() == [
        ("AAA", "cash_dividend", "regular"),
        ("BBB", "split", "split"),
        ("PULM", "reverse_split", "reverse_split"),
    ]
