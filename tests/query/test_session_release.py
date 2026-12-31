import json
from datetime import UTC, date, datetime
from types import SimpleNamespace

import polars as pl
import pytest

from usequity.cli import main
from usequity.query import release


def test_half_day_release_rechecks_inputs_and_coverage(tmp_path, monkeypatch):
    day = date(2026, 12, 24)
    close = datetime(2026, 12, 24, 18, tzinfo=UTC)
    now = datetime(2026, 12, 25, 16, tzinfo=UTC)
    lake = SimpleNamespace(snapshot=lambda: 7, root=tmp_path)
    monkeypatch.setattr(release, "open_lake", lambda _: lake)
    frames = {
        "trading_calendar": pl.DataFrame({"close_at": [close]}),
        "daily_bars": pl.DataFrame({"symbol": ["SPY", "QQQ"], "close": [9.0, 11.0]}),
        "returns": pl.DataFrame({"symbol": ["SPY", "QQQ"]}),
        "valuation_metrics": pl.DataFrame({"symbol": ["XYZ"]}),
        "market_breadth": pl.DataFrame({"total_count": [3], "advance_ratio": [0.5]}),
    }

    def read(names, **scope):
        assert scope == {"day": day, "snapshot": 7}
        return {name: frames[name] for name in names}

    lake.load_session = read
    owed = {"gap": 0}
    monkeypatch.setattr(
        release,
        "coverage",
        lambda *a, **k: SimpleNamespace(counts=lambda: {"daily_bars": owed}),
    )
    monkeypatch.setattr(release, "pending", lambda *a, **k: [])
    # The gate itself is the same on a core without the release format.
    monkeypatch.setattr(release, "AVAILABLE", True)
    monkeypatch.setattr(release, "build_release", lambda _, **kw: kw, raising=False)
    monkeypatch.setattr(release, "stable_lake_id", lambda *_, prefix: f"{prefix}-1", raising=False)
    checked = release.session_release(tmp_path, now=now)
    assert not checked["issues"]
    assert checked["lake_id"] == "us-1"
    assert checked["data_versions"]["market_breadth"].startswith("v")
    assert set(checked["data_versions"]) < set(checked["required"])
    with pytest.raises(ValueError, match="snapshot changed"):
        release.session_release(tmp_path, now=now, checked_snapshot=6)
    monkeypatch.setattr(release, "pending", lambda *a, **k: ["adj_factors", "valuation_metrics"])
    owed["gap"] = 1
    frames["returns"] = frames["returns"].head(1)
    frames["trading_calendar"] = pl.DataFrame({"close_at": [now]})
    frames["market_breadth"] = frames["market_breadth"].clear()
    problems = release.session_release(tmp_path, now=now)["issues"]
    for name in (
        "adj_factors",
        "valuation_metrics",
        "daily_bars",
        "returns",
        "market_breadth",
        "trading_calendar",
    ):
        assert any(name in p for p in problems)


def test_only_failures_that_concern_the_closing_tables_block():
    def failed(dataset, check, severity="error"):
        return {"dataset": dataset, "check": check, "severity": severity, "message": "broken"}

    aside = [
        failed("short_volume", "short_volume"),
        failed("lake", "filing_events inputs"),
        failed("lake", "replay short_volume"),
        failed("daily_bars", "daily_bars", "warning"),
    ]
    assert release.blocking(aside) == ()
    closing = [
        failed("daily_bars", "daily_bars"),
        failed("lake", "valuation_metrics inputs"),
        failed("lake", "return rows"),
    ]
    assert release.blocking(aside + closing) == (
        "daily_bars: broken",
        "valuation_metrics inputs: broken",
        "return rows: broken",
    )


def test_the_release_is_written_once_for_the_same_closing_tables(tmp_path):
    argv = ["--root", str(tmp_path)]
    assert main([*argv, "init"]) == 0
    now = datetime(2026, 12, 25, 16, tzinfo=UTC)
    if not release.AVAILABLE:
        with pytest.raises(RuntimeError, match=r"equitylake-core 0\.5"):
            release.session_release(tmp_path, now=now, publish=True)
        assert not (tmp_path / release.RELEASE_FILE).exists()
        return
    first = release.session_release(tmp_path, now=now, publish=True)
    assert first["quality_gate_ok"] is False
    later = release.session_release(tmp_path, now=now.replace(hour=17), publish=True)
    assert later == first
    written = json.loads((tmp_path / release.RELEASE_FILE).read_text(encoding="utf-8"))
    assert written == first


def test_the_install_states_the_rule_versions_a_release_is_compared_with():
    from usequity.query.release import data_versions

    versions = data_versions()
    assert {"returns", "adj_factors"} <= set(versions)
    assert all(version[0] == "v" and version[1:].isdigit() for version in versions.values())
