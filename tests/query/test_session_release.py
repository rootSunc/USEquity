import json
from datetime import UTC, date, datetime
from types import SimpleNamespace

import polars as pl
import pytest

from usequity.query import _manifest, release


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

    def read(_lake, name, *, start, end, snapshot, sort):
        assert start == end == day
        assert snapshot == 7
        return frames[name]

    monkeypatch.setattr(release.Lake, "load", read)
    monkeypatch.setattr(release, "pending", lambda *a, **k: [])
    monkeypatch.setattr(release, "build_release", lambda _, **kw: kw)
    assert not release.session_release(tmp_path, now=now)["issues"]
    with pytest.raises(ValueError, match="snapshot changed"):
        release.session_release(tmp_path, now=now, checked_snapshot=6)
    monkeypatch.setattr(release, "pending", lambda *a, **k: ["adj_factors", "valuation_metrics"])
    frames["returns"] = frames["returns"].head(1)
    frames["trading_calendar"] = pl.DataFrame({"close_at": [now]})
    frames["market_breadth"] = frames["market_breadth"].clear()
    problems = release.session_release(tmp_path, now=now)["issues"]
    for name in (
        "adj_factors",
        "valuation_metrics",
        "returns",
        "market_breadth",
        "trading_calendar",
    ):
        assert any(name in p for p in problems)


def test_manifest_tracks_the_checked_revision_and_preserves_retries(tmp_path):
    lake = SimpleNamespace(
        root=tmp_path,
        snapshot=lambda: 7,
        revisions=lambda: [
            {"dataset": "daily_bars", "snapshot": 1, "revision_id": "old"},
            {"dataset": "daily_bars", "snapshot": 7, "revision_id": "checked"},
            {"dataset": "daily_bars", "snapshot": 8, "revision_id": "future"},
        ],
    )
    args = dict(
        root=tmp_path,
        market="us",
        session=date(2026, 12, 24),
        snapshot=7,
        required=("daily_bars", "returns"),
        issues=(),
        now=datetime(2026, 12, 25, 16, tzinfo=UTC),
    )
    payload = _manifest.build_release(lake, **args)
    assert payload["revisions"] == {"daily_bars": "checked"}
    assert payload["quality_gate_ok"] is False
    assert payload["quality_issues"] == ["missing revision: returns"]
    target = _manifest.publish_release(lake, tmp_path, payload)
    assert json.loads(target.read_text()) == payload
    retry = _manifest.build_release(lake, **{**args, "now": args["now"].replace(hour=17)})
    assert retry["release_id"] == payload["release_id"]
    _manifest.publish_release(lake, tmp_path, retry)
    assert json.loads(target.read_text()) == payload
    with pytest.raises(ValueError, match="move backwards"):
        _manifest.publish_release(lake, tmp_path, dict(payload, session_date="2026-12-23"))
    lake.snapshot = lambda: 8
    with pytest.raises(ValueError, match="snapshot changed"):
        _manifest.publish_release(lake, tmp_path, payload)
