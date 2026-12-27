"""Offline checks for the four-week readiness experiment."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, time, timedelta

import pytest
from equitylake_core.arrivals import tracked
from equitylake_core.source import Fetcher, Policy, Response

from usequity.calendar import EASTERN, sessions
from usequity.cli import main
from usequity.diagnostics import probes, readiness
from usequity.diagnostics.probes import Observation
from usequity.market import REGISTRY

DAY = date(2026, 12, 22)
NEXT = DAY + timedelta(days=1)


def _at(hour, minute=0, day=DAY):
    return datetime.combine(day, time(hour, minute), EASTERN)


def _row(slot, result, day=DAY, delay=1):
    return Observation("daily_bars", day, slot, slot, slot + timedelta(seconds=delay), result)


def test_plan_is_session_based_with_early_close_and_overnight_slots(capsys):
    assert set(probes.DATASETS) == {s.name for s in REGISTRY if tracked(s)}
    assert main(["readiness", "plan", "--start", str(DAY)]) == 0
    plan = json.loads(capsys.readouterr().out)
    days = {p["day"] for p in plan}
    assert len(plan) == 5 * len(days)
    assert "2026-12-25" not in days and "2027-01-01" not in days
    assert min(days) == str(DAY) and max(days) == "2027-01-15"
    christmas_eve = [p["slot"] for p in plan if p["day"] == "2026-12-24"]
    assert christmas_eve[0] == "2026-12-24T14:35:00-05:00"
    assert christmas_eve[-1] == "2026-12-25T05:45:00-05:00"
    spring = list(probes.slots(date(2026, 3, 6)))
    assert spring[0][1].astimezone(UTC).hour == 21
    assert spring[5][1].astimezone(UTC).hour == 21
    assert spring[5][1].hour == 17


def test_claim_once_stop_on_success_and_no_raw_or_lake_writes(tmp_path, monkeypatch):
    lake = tmp_path / "lake"
    log = tmp_path / "survey" / "data.sqlite"
    responses = iter(
        [
            Response(200, b'{"bars":{}}'),
            Response(
                200,
                b'{"trades":{"SPY":[{"t":"2026-12-22T21:00:02Z","p":5,"s":6,"x":"P","c":["M"]}]}}',
            ),
            Response(403, b"private response"),
            Response(200, b'{"bars":{"SPY":[{"t":"2026-12-22T05:00:00Z","c":3}]}}'),
            Response(
                200,
                b"Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market\n20261222|AAA|3|0|5|Q\n1",
            ),
        ]
    )
    policies = {name: Policy(name, attempts=1) for name in ("alpaca", "finra")}
    fetcher = Fetcher(policies, transport=lambda *_: next(responses))
    monkeypatch.setattr(probes, "_fetcher", lambda root: fetcher)

    def tick(at):
        return probes.tick(lake, log, DAY, clock=lambda: at)

    first, second = _at(16, 36), _at(18, 30)
    assert tick(_at(16, 34)) == {}
    assert tick(_at(16, 45)) == {}
    assert tick(_at(16, 36, DAY + timedelta(days=28))) == {}
    assert not log.exists()
    assert tick(first) == dict(
        daily_bars="empty", official_closes="success", short_volume="http_403"
    )
    assert tick(first) == {}
    assert tick(second) == dict(daily_bars="success", short_volume="success")
    assert tick(_at(21)) == {}
    assert fetcher.requests == {"alpaca": 3, "finra": 2}
    assert not lake.exists()
    assert b"private response" not in log.read_bytes() and b"SPY" not in log.read_bytes()
    actual = probes.observations(log)
    assert len(actual) == 5 and actual[0].started == first
    with pytest.raises(ValueError, match="outside"):
        probes.tick(lake, lake / "catalog.sqlite", DAY, clock=lambda: first)


@pytest.mark.parametrize(
    ("dataset", "body", "expected"),
    [
        ("daily_bars", b'{"message":"no"}', "invalid"),
        ("daily_bars", b'{"bars":{},"next_page_token":"next"}', "invalid"),
        ("daily_bars", b'{"bars":{"SPY":[{"t":"2026-12-21","c":4}]}}', "invalid"),
        ("official_closes", b'{"trades":{"SPY":[{"c":["@"]}]}}', "no_print"),
        (
            "official_closes",
            b'{"trades":{"SPY":[{"t":"2026-12-21T21:00:00Z","p":4,"s":1,"c":["6"]}]}}',
            "invalid",
        ),
        ("short_volume", b"error", "invalid"),
        (
            "short_volume",
            b"Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market\n0",
            "empty",
        ),
    ],
)
def test_bad_answers_give_no_readiness_bound(dataset, body, expected):
    assert probes._classify(dataset, sessions(DAY, DAY)[0], body) == expected


def test_no_credentials_or_refusals_are_not_empty(tmp_path, monkeypatch):
    log = tmp_path / "data.sqlite"
    fetcher = Fetcher(
        {"finra": Policy("finra", attempts=1)}, transport=lambda *_: Response(429, b"")
    )
    monkeypatch.setattr(probes, "_fetcher", lambda root: fetcher)
    got = probes.tick(tmp_path / "lake", log, DAY, clock=lambda: _at(16, 36))
    assert got == dict(daily_bars="disabled", official_closes="disabled", short_volume="http_429")
    assert readiness._independent(probes.observations(log))["first_success"]["n"] == 0


def test_empty_bounds_are_per_session_and_ignore_failed_or_late_answers():
    result = readiness._independent(
        [
            _row(_at(16, 35), "empty"),
            _row(_at(18, 30), "empty"),
            _row(_at(21), "http_429"),
            _row(_at(3, 0, NEXT), "success"),
            _row(_at(5, 45, NEXT), "success"),
            _row(_at(6, 30, NEXT), "success"),
            _row(_at(21, 0, NEXT), "empty", NEXT),
        ]
    )
    assert result["first_success"]["n"] == 1
    assert result["first_success"]["p50"] == "T+1 03:00:01"
    assert result["bounded"] == 1
    assert result["windows"][0]["last_empty"] == _at(18, 30).isoformat()
    assert result["windows"][1]["first_success"] is None
    assert "few_sessions" in result["hold_reasons"]


def test_four_weeks_of_fixed_asks_do_not_establish_readiness():
    days = [s.day for s in sessions(date(2026, 3, 2), date(2026, 3, 27))]
    fixed = [_row(_at(21, 0, d), "success", d, i + 1) for i, d in enumerate(days)]
    summary = readiness._independent(fixed)
    assert summary["first_success"]["n"] == 20
    assert summary["hold_reasons"] == ["fixed_clock", "no_lower_bound"]
    # Nearest rank 18 of 20 is after midnight, even across a DST change.
    varied = fixed[:17] + [_row(_at(3, 0, d + timedelta(days=1)), "success", d) for d in days[17:]]
    varied.extend(_row(_at(18, 30, d), "empty", d) for d in days)
    full = readiness._independent(varied)
    assert full["first_success"]["p50"] == "T+0 21:00:10"
    assert full["first_success"]["p90"] == "T+1 03:00:01"
    assert full["bounded"] == 20 and full["hold_reasons"] == []


def _step(start, wrote=True):
    return readiness.Step("daily_bars", start, start + timedelta(minutes=8), (1,), wrote, False)


def test_late_start_means_run_start_not_publication_and_baseline_wins():
    def kind(start, run="daily-20261222", baseline=False):
        return readiness._kind(
            DAY, run, baseline, _at(7, 30, NEXT), _step(start) if start else None
        )

    assert kind(None) == "unknown_start"
    assert kind(_at(6, 34, NEXT)) == "normal"
    assert kind(_at(6, 36, NEXT)) == "late_start"
    assert kind(_at(6, 30, NEXT), "backfill-202612") == "backfill"
    assert kind(_at(3, 0, NEXT)) == "early_start"
    assert kind(_at(6, 30, NEXT + timedelta(days=1))) == "backfill"
    assert kind(None, "backfill-202612", True) == "baseline"


def test_replay_preserves_catchups_and_detects_a_missed_retry():
    history = [_step(_at(6, 30)), _step(_at(9)), _step(_at(6, 30, NEXT))]
    result = readiness._replay(history, time(5, 30))
    risks = result["replace_at_risk"]
    assert len(risks) == 2 and result["retaining_original_at_risk"] == []
    assert risks[0]["next_opportunity"] == _at(9, 8).isoformat()
    assert risks[1]["next_opportunity"] is None
    assert readiness._replay(history, time(6, 30))["replace_at_risk"] == []
    later = readiness._replay(history, time(7))
    assert later["replace_at_risk"][0]["next_opportunity"] == _at(7, 8).isoformat()


def test_unrelated_journal_is_never_used_for_probes(tmp_path, monkeypatch):
    import sqlite3
    from contextlib import closing

    log = tmp_path / "other.sqlite"
    with closing(sqlite3.connect(log)) as db:
        db.execute("CREATE TABLE unrelated (id INTEGER)")
    before = log.read_bytes()
    monkeypatch.setattr(probes, "_fetcher", lambda root: Fetcher({}))
    with pytest.raises(ValueError, match="dedicated"):
        probes.tick(tmp_path / "lake", log, DAY, clock=lambda: _at(16, 36))
    with pytest.raises(ValueError, match="cannot read"):
        probes.observations(log)
    assert log.read_bytes() == before
