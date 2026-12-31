"""A valid alert counts toward coverage. Future dates and gaps never do."""

from __future__ import annotations

import importlib.util
import json
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "monitor_window.py"
spec = importlib.util.spec_from_file_location("monitor_window", SCRIPT)
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)

FIRST = date(2026, 12, 21)
AFTER = datetime(2027, 1, 23, tzinfo=UTC)


def report(session):
    volume = dict(applicable=False, reason="early close", differences=[])
    if not session.early_close:
        change = dict(
            symbol="ABC",
            trade_delta=1,
            volume_delta=1,
            d_one_share_odd_lots=2,
            bar_trades=8,
            bar_volume=100,
        )
        volume = dict(
            applicable=True,
            minute="15:42",
            requested=5,
            compared=2,
            tick_count=13,
            trades_only=1,
            neither=2,
            matched_with_d_one_share=1,
            differences=[change],
            eligible_without_bar=[],
            ohlc_mismatch=[],
            trade_delta=1,
            volume_delta=1,
        )
    return dict(
        day=str(session.day),
        snapshot=1,
        started="2027-01-22T13:00:00+00:00",
        finished="2027-01-22T13:10:00+00:00",
        version={"usequity": "test"},
        status="clear",
        prices=dict(compared=5, fields=[], stale_flags=[]),
        volume=volume,
    )


def save(folder, data):
    (folder / f"{data['day']}.json").write_text(json.dumps(data))


def test_short_session_counts_once_but_adds_no_volume_observation(tmp_path):
    for session in audit.window(FIRST, 20, True):
        save(tmp_path, report(session))
    for extend, end, size in [(False, "2027-01-20", 20), (True, "2027-01-21", 21)]:
        result = audit.summarize(tmp_path, FIRST, full=extend, now=AFTER)
        assert result["complete"] and result["last"] == end
        assert result["states"] == {"checked": size}
        assert result["comparable_days"] == size - 1
        assert result["days"][3]["day"] == "2026-12-24"
        assert result["days"][3]["applicable"] is False
        t = result["totals"]
        assert t["days_with_differences"] == t["small_with_candidates"] == size - 1
        assert t["pooled_rate"] == t["median_rate"] == 0.5
        assert t["unique_symbols"] == t["affected_every_day"] == 1
        assert t["compared"] == 2 * (size - 1)


def test_does_not_replace_a_gap_or_count_a_retry(tmp_path):
    seq = audit.window(FIRST, 4, False)
    for s in seq[1:]:
        save(tmp_path, report(s))
    (tmp_path / "2026-12-22.retry").touch()
    result = audit.summarize(tmp_path, FIRST, 3, now=AFTER)
    assert not result["complete"]
    assert result["states"] == dict(missing=1, retry=1, checked=1)
    assert result["comparable_days"] == 1


def test_new_york_deadline_and_unreadable_report(tmp_path):
    (tmp_path / "2026-12-21.json").write_text("bad")
    for minute, state in [(29, "not_due"), (30, "invalid")]:
        result = audit.summarize(
            tmp_path, FIRST, 1, now=datetime(2026, 12, 22, 12, minute, tzinfo=UTC)
        )
        assert not result["complete"]
        assert result["states"] == {state: 1} and not result["totals"]


@pytest.mark.parametrize(
    "kind",
    [
        "unfinished",
        "date",
        "count",
        "duplicate",
        "summary",
        "minute",
        "negative",
        "silent",
        "minute_on_short_day",
        "nan",
    ],
)
def test_corrupt_data_never_counts_as_completed(tmp_path, kind):
    session = audit.window(FIRST, 4, False)[3 if kind == "minute_on_short_day" else 0]
    data = report(session)
    v = data["volume"]
    if kind == "unfinished":
        data["status"] = "incomplete"
    elif kind == "date":
        data["day"] = "2026-12-22"
    elif kind == "count":
        v["neither"] += 1
    elif kind == "duplicate":
        v["differences"] *= 2
        v.update(trade_delta=2, volume_delta=2, matched_with_d_one_share=0)
    elif kind == "summary":
        v["trade_delta"] = 7
    elif kind == "minute":
        v["minute"] = "15:41"
    elif kind == "negative":
        v["compared"] = -1
    elif kind == "silent":
        v["differences"][0].update(trade_delta=2, volume_delta=200, bar_volume=1000)
        v.update(trade_delta=2, volume_delta=200)
        data["status"] = "clear"
    elif kind == "minute_on_short_day":
        v["applicable"] = True
    elif kind == "nan":
        v["volume_delta"] = float("nan")
    (tmp_path / f"{session.day}.json").write_text(json.dumps(data))
    result = audit.summarize(tmp_path, session.day, 1, now=AFTER)
    assert result["states"] == {"invalid": 1}
    assert not result["complete"] and not result["totals"]


def test_replays_cannot_fill_production_window_or_vice_versa(tmp_path):
    data = report(audit.window(FIRST, 1, False)[0])
    save(tmp_path, data)
    assert not audit.summarize(tmp_path, FIRST, 1, historical=True)["complete"]
    data["mode"] = "historical-volume"
    save(tmp_path, data)
    assert audit.summarize(tmp_path, FIRST, 1, historical=True)["complete"]
    assert not audit.summarize(tmp_path, FIRST, 1, now=AFTER)["complete"]


def test_cli_exit_reports_coverage_not_alerts(tmp_path, monkeypatch, capsys):
    data = report(audit.window(FIRST, 1, False)[0])
    data["mode"] = "historical-volume"
    monkeypatch.setattr(
        "sys.argv",
        [str(SCRIPT), "--historical", str(tmp_path), "--since", str(FIRST), "--days", "1"],
    )
    assert audit.main() == 2
    assert json.loads(capsys.readouterr().out)["states"] == {"missing": 1}
    save(tmp_path, data)
    assert audit.main() == 0
    assert json.loads(capsys.readouterr().out)["totals"]["differences"] == 1
