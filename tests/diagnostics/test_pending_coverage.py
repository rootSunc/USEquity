"""Whole-lake alerts use the same first eligible sync as the readiness view."""

from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import polars as pl
import pytest
from equitylake_core.app.steps import Status
from equitylake_core.plan import DatasetPlan, Plan, Scope

from usequity import access, health, schedule
from usequity.calendar import EASTERN
from usequity.console import operations
from usequity.datasets.daily_bars import coverage as bars
from usequity.diagnostics import verify
from usequity.schedule import sync_window

DAY = date(2026, 12, 24)
NOW = datetime(2026, 12, 24, 13, 30, tzinfo=EASTERN)
PENDING = {
    "daily_bars": "2026-12-24",
    "official_closes": "2026-12-24",
    "short_volume": "2026-12-24",
    "corporate_actions": "2026-12-23",
}


def _gaps(name, *periods):
    cells = pl.DataFrame({"period": periods}).with_columns(entity=pl.lit(""), state=pl.lit("gap"))
    return DatasetPlan(name, cells)


@pytest.fixture
def due(tmp_path, monkeypatch):
    lake = SimpleNamespace(root=tmp_path)
    plan = Plan(Scope(DAY - timedelta(days=10), DAY), NOW)
    plan.datasets.update({name: _gaps(name, period) for name, period in PENDING.items()})
    monkeypatch.setattr(health, "coverage", lambda lake, now: plan)
    monkeypatch.setattr(health, "refreshed_on", lambda lake, name: date(2026, 12, 22))
    monkeypatch.setattr(access, "unsourced", lambda root: set())
    monkeypatch.setattr(bars, "pending", lambda lake: {})
    monkeypatch.setattr(sync_window, "timer", lambda root: {"state": "active", "at": "06:30"})
    return lake, plan


def test_new_session_and_lagged_refresh_are_informational_and_still_owed(due):
    lake, plan = due
    before = plan.counts()
    (check,) = verify._coverage(lake, NOW.astimezone(UTC))
    assert check.state == "info" and check.pending_sync == PENDING
    assert "待同步" in check.detail and "corporate_actions 2026-12-23" in check.detail
    assert plan.counts() == before and not (lake.root / health.RUNS).exists()
    finding = verify.as_finding(check)
    assert "passed" not in finding and verify.as_check(finding) == check
    verify.save(verify.Verification(7, [], [finding], at=NOW), lake.root)
    saved = operations._check(lake.root, 7)
    assert saved["warnings"] == 0
    assert saved["pending_sync"] == {k: date.fromisoformat(v) for k, v in PENDING.items()}


def test_defer_only_new_gaps_with_fresh_prior_coverage(due, monkeypatch):
    lake, plan = due
    plan.datasets["short_volume"] = _gaps("short_volume", "2026-12-23", "2026-12-24")
    plan.datasets["treasury_rates"] = _gaps("treasury_rates", "2026-12-23")
    monkeypatch.setattr(health, "refreshed_on", lambda lake, name: date(2026, 12, 21))
    monkeypatch.setattr(bars, "pending", lambda lake: {DAY: {"MISSING"}})
    monkeypatch.setattr(access, "unsourced", lambda root: {"official_closes"})
    (check,) = verify._coverage(lake, NOW)
    assert check.state == "warn" and check.pending_sync == {"short_volume": str(DAY)}
    assert "corporate_actions 1, daily_bars 1, short_volume 1, treasury_rates 1" in check.detail
    assert "no source for official_closes" in check.detail
    assert plan.counts()["short_volume"]["gap"] == 2


def test_auto_check_stops_waiting_as_soon_as_its_sync_finishes(due, monkeypatch):
    lake, _ = due
    journal = health.journal(lake.root)
    start = datetime(2026, 12, 25, 6, 30, tzinfo=EASTERN)
    journal.record(
        "daily",
        "update",
        started_at=start.isoformat(),
        status="degraded",
        finished_at=(start + timedelta(minutes=5)).isoformat(),
    )

    def running(root, today):
        job = {"command": "sync", "scheduled": True, "state": "running"}
        return {"active": [job], "attempts": []}

    monkeypatch.setattr(sync_window, "queue", running)
    now = start + timedelta(minutes=6)
    assert verify._coverage(lake, now)[0].pending_sync == PENDING
    with journal.run("check", metadata={"origin_run": "daily"}) as run:
        (check,) = verify._coverage(lake, now)
        assert check.state == "warn" and not check.pending_sync
        assert all(f"{name} 1" in check.detail for name in PENDING)
        run.finish(Status.SUCCESS)
    monkeypatch.setattr(sync_window, "queue", lambda root, today: {"active": [], "attempts": []})
    assert verify._coverage(lake, now)[0].state == "warn"


def test_no_deferral_with_expired_window_or_unreliable_schedule(due, monkeypatch):
    lake, _ = due
    # The calendar stays on Thursday through Christmas and the weekend.
    assert verify._coverage(lake, NOW + timedelta(days=2))[0].state == "warn"
    # A stale lake calendar must never turn an older gap into a new one.
    assert verify._coverage(lake, NOW + timedelta(days=4, hours=4))[0].state == "warn"
    claims = lake.root / schedule.CLAIMS
    claims.parent.mkdir()
    claims.write_text("invalid")
    assert verify._coverage(lake, NOW)[0].state == "warn"
    claims.unlink()
    monkeypatch.setattr(sync_window, "timer", lambda root: {"state": "inactive"})
    assert verify._coverage(lake, NOW)[0].state == "warn"
