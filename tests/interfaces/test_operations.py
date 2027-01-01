"""Operations reads real lake evidence without applying any change to the lake."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from equitylake_core.app.jobs import JobState
from equitylake_core.app.steps import Outcome, Status
from httpx import ASGITransport, AsyncClient

from usequity import console, health, jobs, sample, schedule
from usequity.calendar import EASTERN
from usequity.console import operations
from usequity.datasets.daily_bars import coverage
from usequity.diagnostics import verify
from usequity.monitor.service import DIRECTORY
from usequity.schedule import sync_window

NOW = datetime(2024, 2, 1, 8, 0, tzinfo=EASTERN)


@pytest.fixture
def dashboard(tmp_path, monkeypatch):
    lake = sample.build(tmp_path / "sample")
    monkeypatch.setattr(
        schedule,
        "installed",
        lambda root: SimpleNamespace(
            argv=["useq", "schedule", "tick", "--at", "07:10"],
            observe=lambda: {"active": True, "owned": True},
        ),
    )
    return console.build(lake.root)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_console_reuses_core_and_serves_both_offline_guides(dashboard):
    root = dashboard.lake.root
    before = dashboard.lake.snapshot()
    transport = ASGITransport(app=console.create_app(dashboard))
    async with AsyncClient(transport=transport, base_url="http://localhost") as client:
        home = (await client.get("/")).text
        assert 'href="/ops"' in home and 'src="/static/app.js"' in home
        ops = (await client.get("/ops")).text
        assert 'src="/ops-assets/ops.js"' in ops
        assert 'href="/docs/operations/troubleshooting/"' in ops
        assert (await client.get("/ops-assets/ops.css")).is_success
        assert (await client.get("/ops-assets/ops.js")).is_success
        assert 'href="/ops-assets/logo.png"' in home
        icon = await client.get("/ops-assets/logo.png")
        assert icon.headers["content-type"] == "image/png"
        assert (await client.get("/favicon.ico", follow_redirects=True)).content == icon.content
        assert 'rel="apple-touch-icon" href="/ops-assets/logo.png"' in ops
        assert (await client.get("/api/overview")).json()["title"] == "USEquity"
        assert (await client.get("/api/runs")).json() == []
        assert (await client.get("/api/checks")).json() is None
        response = await client.get("/api/ops/status")
        assert response.headers["cache-control"] == "no-store"
        body = response.json()
        assert body["timer"] == {"state": "active", "at": "07:10"}
        assert body["readiness"]["calendar_through"] == "2024-01-31"
        assert body["queue"] == {"active": [], "attempts": []}
        assert body["check"]["state"] == "missing"
        assert (await client.get("/api/ops/cross-source")).json() == {"state": "missing"}
        for path in (
            "/ops",
            "/api/ops/status",
            "/api/ops/cross-source",
            "/docs/operations/troubleshooting/",
        ):
            assert (await client.post(path)).status_code == 405
            assert (await client.get(path, headers={"Host": "invalid.example"})).status_code == 403
        guide = (await client.get("/docs/operations/troubleshooting/")).text
        assert "A FINRA file" in guide and 'id="short-volume"' in guide
        legacy = await client.get("/docs/zh/operations/troubleshooting/", follow_redirects=True)
        assert legacy.text == guide
    assert dashboard.lake.snapshot() == before
    for path in (health.RUNS, schedule.CLAIMS, verify.REPORT, DIRECTORY):
        assert not (root / path).exists()


def test_session_coverage_and_partial_evidence(dashboard):
    lake = dashboard.lake
    day = NOW.date() - timedelta(days=1)
    first = operations.status(lake, dashboard.journal, now=NOW)
    assert first["target"] == day
    state = first["readiness"]["tables"]
    assert state["daily_bars"]["state"] == "covered"
    assert state["short_volume"]["state"] == "gap"
    # There is no finished sync yet. The raw gap still counts in the coverage plan.
    assert state["short_volume"]["pending_sync"]
    assert state["short_volume"]["older_gaps"] == len(sample.SESSIONS) - 1
    assert state["filings"]["through"] is None
    assert state["filings"]["expected"] == day

    with lake.write("missing") as write:
        coverage.record(write, day, None, {"UNSEEN"})
        write.complete("filings", [day.isoformat()])
        write.commit()
    second = operations.status(lake, dashboard.journal, now=NOW)["readiness"]
    assert second["tables"]["daily_bars"]["state"] == "partial"
    assert second["missing_symbols"] == 1
    assert second["tables"]["filings"]["state"] == "covered"

    stale = operations.status(lake, dashboard.journal, now=NOW + timedelta(days=1))
    assert stale["target"] == NOW.date()
    assert stale["readiness"]["tables"]["daily_bars"]["state"] == "unknown"


def _pending_at(local, *, attempts=(), active=(), runs=(), claims=None, timer=None):
    now = datetime.fromisoformat(local).replace(tzinfo=EASTERN)
    tables = {
        name: {"source": "vendor", "state": "gap"}
        for name in (*operations.SESSION_TABLES, "filings")
    }
    expected = now.astimezone(UTC).date() - timedelta(days=1)
    tables["filings"].update(expected=expected, through=expected - timedelta(days=1))
    operations._mark_pending(
        tables,
        sync_window.settled_session(now),
        now,
        timer or {"state": "active", "at": "07:10"},
        claims or {},
        {"attempts": attempts, "active": active},
        list(runs),
    )
    return {name for name, item in tables.items() if item.get("pending_sync")}


def test_wait_for_sync_to_finish_before_alerting_on_the_new_target():
    all_tables = {*operations.SESSION_TABLES, "filings"}
    assert _pending_at("2024-02-01T07:09") == all_tables
    assert _pending_at("2024-02-01T07:10") == all_tables
    finished = {"started": NOW - timedelta(minutes=45), "finished": NOW, "state": "degraded"}
    assert not _pending_at("2024-02-01T08:01", runs=[finished])
    done = {"state": "done", "started": finished["started"]}
    assert not _pending_at("2024-02-01T08:01", attempts=[done])
    for command in ("sync", "update"):
        assert (
            _pending_at("2024-02-01T08:01", runs=[finished], active=[{"command": command}])
            == all_tables
        )
    assert not _pending_at("2024-02-01T08:01", runs=[finished], active=[{"command": "repair"}])
    retry = {"retry_at": NOW + timedelta(minutes=10)}
    assert _pending_at("2024-02-01T08:01", attempts=[done], claims=retry) == all_tables
    running = {**finished, "state": "running", "finished": None}
    assert _pending_at("2024-02-01T08:02", runs=[running, finished]) == all_tables


def test_only_defer_the_first_eligible_sync_for_each_dataset():
    morning = datetime(2024, 7, 3, 7, 10, tzinfo=EASTERN)
    runs = [{"state": "success", "started": morning, "finished": morning + timedelta(minutes=5)}]
    # Early close, then a different cutoff for SEC. July 4 is a holiday.
    assert not _pending_at("2024-07-03T13:29", runs=runs)
    assert _pending_at("2024-07-03T13:30", runs=runs) == set(operations.SESSION_TABLES)
    assert _pending_at("2024-07-03T20:00", runs=runs) == {*operations.SESSION_TABLES, "filings"}
    assert _pending_at("2024-07-05T05:30") == {"filings"}
    assert _pending_at("2024-03-11T06:00") == {"filings"}
    evening = {"state": "active", "at": "17:00"}
    assert _pending_at("2024-02-01T06:00", timer=evening) == {"filings"}
    for state in ("unknown", "inactive", "not_installed"):
        assert not _pending_at("2024-02-01T06:00", timer={"state": state})


def test_pending_sync_does_not_hide_existing_evidence():
    tables = {
        "daily_bars": {"source": "alpaca", "state": "partial"},
        "official_closes": {"source": None, "state": "gap"},
        "short_volume": {"source": "finra", "state": "lost"},
        "filings": {
            "source": "sec",
            "state": "gap",
            "through": date(2024, 1, 29),
            "expected": date(2024, 1, 31),
        },
    }
    now = NOW.replace(hour=5)
    operations._mark_pending(
        tables,
        sync_window.settled_session(now),
        now,
        {"state": "active", "at": "06:30"},
        {},
        {"active": [], "attempts": []},
        [],
    )
    assert not any(t.get("pending_sync") for t in tables.values())


@pytest.mark.parametrize(
    ("local", "target"),
    [
        ("2024-07-03T13:29", "2024-07-02"),
        ("2024-07-03T13:30", "2024-07-03"),
        ("2024-07-04T22:00", "2024-07-03"),
        ("2024-03-11T06:30", "2024-03-08"),
    ],
)
def test_session_cutoff_in_new_york(local, target):
    now = datetime.fromisoformat(local).replace(tzinfo=EASTERN)
    assert operations.target_session(now.astimezone(UTC)).isoformat() == target


def test_waiting_and_retries_expire_on_new_york_day(tmp_path):
    claims = tmp_path / schedule.CLAIMS
    claims.parent.mkdir()
    today = NOW.date()
    retry = NOW.astimezone(UTC).isoformat()
    value = {"update": str(today), "attempt": 2, "retry_at": retry}
    claims.write_text(json.dumps(value))
    assert sync_window.claims(tmp_path, today) == {"attempt": 2, "retry_at": NOW}
    value["waiting"] = {"day": str(today), "lid": True, "since": retry}
    claims.write_text(json.dumps(value))
    assert sync_window.claims(tmp_path, today)["waiting"] == "sleep"
    assert sync_window.claims(tmp_path, today + timedelta(days=1)) == {}
    claims.write_text("[]")
    assert sync_window.claims(tmp_path, today) == {"unreadable": True}


def test_queue_distinguishes_scheduled_attempts_from_manual_writes(tmp_path, monkeypatch):
    stamp = NOW.astimezone(UTC).isoformat()
    monkeypatch.setattr("equitylake_core.app.jobs._now", lambda: stamp)
    table = jobs.jobs(tmp_path)
    job = table.submit("command", {"argv": ["sync"]}, requested_by="schedule")
    table.close(job.job_id, JobState.DONE, exit_code=2)
    table.submit(
        "command",
        {"argv": ["repair", "private-argument"], "cwd": "private-cwd"},
        requested_by="terminal",
    )
    path = tmp_path / health.RUNS
    before = path.read_bytes()
    queue = sync_window.queue(tmp_path, NOW.date())
    assert queue["attempts"][0]["finished"] == NOW
    assert [item["exit"] for item in queue["attempts"]] == [2]
    assert [item["command"] for item in queue["active"]] == ["repair"]
    assert "private" not in repr(queue)
    assert sync_window.queue(tmp_path, NOW.date() + timedelta(days=1))["active"] == queue["active"]
    journal = operations.ConsoleJournal(path, lock_root=tmp_path)
    assert journal.runs() == []
    assert path.read_bytes() == before


def test_journal_only_database_stays_unchanged(tmp_path):
    health.journal(tmp_path).record(
        "r1",
        "update",
        started_at=NOW.isoformat(),
        status="degraded",
        metadata={"exit": 2, "missing": ["2024-01-31"], "notes": "private"},
    )
    path = tmp_path / health.RUNS
    before = path.read_bytes()
    journal = operations.ConsoleJournal(path, lock_root=tmp_path)
    assert not sync_window.queue(tmp_path, NOW.date())["active"]
    runs = operations._runs(journal)
    assert runs[0]["missing"] == 1 and runs[0]["state"] == "degraded"
    assert "private" not in repr(runs)
    assert path.read_bytes() == before


@pytest.mark.parametrize(("exit_code", "state"), [(0, "success"), (2, "degraded"), (3, "failed")])
def test_scheduled_event_uses_sync_end_even_while_check_runs(tmp_path, exit_code, state):
    _record_run(tmp_path, "sync", "update", 0, state, {"exit": exit_code}, {})
    journal = health.journal(tmp_path)
    runs = operations._runs(journal)
    job = {"state": "running", "started": NOW, "finished": None, "exit": None}
    queue = {"attempts": [job]}
    operations._match_attempts(queue, runs, "unrelated")
    assert "sync_id" not in job
    with journal.run("check", metadata={"origin_run": "sync"}) as check:
        active = operations._check(tmp_path, 7, journal)
        operations._match_attempts(queue, runs, active["origin_run"])
        assert job["sync_id"] == runs[0]["id"]
        check.finish(Status.SUCCESS)
    finished = NOW + timedelta(minutes=3)
    done = {"state": "done", "started": NOW, "finished": finished, "exit": exit_code}
    wrong = {**done, "exit": 1}
    operations._match_attempts({"attempts": [done, wrong]}, runs)
    assert done["sync_id"] == runs[0]["id"] and "sync_id" not in wrong
    assert runs[0]["finished"] == NOW + timedelta(minutes=1)
    assert done["finished"] == finished
    # Never choose between two plausible syncs inside a single job interval.
    ambiguous = {**done}
    del ambiguous["sync_id"]
    operations._match_attempts({"attempts": [ambiguous]}, [*runs, {**runs[0], "id": "other"}])
    assert "sync_id" not in ambiguous


def _record_run(root, name, job, minutes, state, meta, steps):
    log = health.journal(root)
    start = NOW + timedelta(minutes=minutes)
    log.record(
        name,
        job,
        started_at=start.isoformat(),
        status=state,
        finished_at=(start + timedelta(minutes=1)).isoformat() if state != "running" else None,
        metadata=meta,
    )
    for step, outcome in steps.items():
        log.record_step(name, step, outcome)


def test_repairs_require_all_affected_steps_and_historical_coverage(tmp_path):
    day = "2024-01-31"
    _record_run(
        tmp_path,
        "sync",
        "update",
        0,
        "failed",
        {"exit": 3, "missing": [day], "failed": ["short volume", "sec"]},
        {
            "daily bars": Outcome(Status.DEGRADED),
            "official closes": Outcome(Status.DEGRADED),
            "short volume": Outcome.failed("offline"),
            "sec": Outcome.failed("offline"),
            "retention": Outcome(Status.BLOCKED),
        },
    )
    path = tmp_path / health.RUNS
    reader = operations.ConsoleJournal(path, lock_root=tmp_path)
    meta = {"origin_run": "sync", "date": day, "exit": 0, "purpose": "private"}
    _record_run(
        tmp_path,
        "prices",
        "repair",
        10,
        "success",
        {**meta, "base": 41},
        {
            "daily bars": Outcome.success(snapshots=[42]),
            "official closes": Outcome.success(snapshots=[43]),
            "short volume": Outcome.success(snapshots=[44]),
        },
    )
    covered = {name: {day} for name in operations.SESSION_TABLES}
    indexed = date.fromisoformat(day)
    assert not operations._runs(reader, covered=covered, indexed=indexed)[0]["repaired"]
    _record_run(
        tmp_path,
        "filings",
        "repair",
        20,
        "success",
        {**meta, "base": 44},
        {"sec": Outcome.success(snapshots=[45, 46])},
    )
    before = path.read_bytes()
    assert not operations._runs(reader, covered=covered, indexed=indexed - timedelta(days=1))[0][
        "repaired"
    ]
    gaps = {**covered, "daily_bars": set()}
    assert not operations._runs(reader, covered=gaps, indexed=indexed)[0]["repaired"]
    (run,) = operations._runs(reader, covered=covered, indexed=indexed)
    assert run["repaired"] and run["state"] == "failed" and run["exit"] == 3
    assert run["missing"] == 1 and run["failed"] == 2
    assert [r["id"] for r in run["repairs"]] == ["prices", "filings"]
    assert [r["snapshot"] for r in run["repairs"]] == [44, 46]
    assert run["repairs"][0]["steps"] == ["daily bars", "official closes", "short volume"]
    assert "private" not in repr(run)
    assert path.read_bytes() == before

    job = {
        "state": "done",
        "exit": 3,
        "started": NOW + timedelta(milliseconds=9),
        "finished": NOW + timedelta(minutes=2),
    }
    queue = {"attempts": [{**job, "started": NOW + timedelta(minutes=1)}, job]}
    operations._match_attempts(queue, [run])
    assert job["repaired"] and not queue["attempts"][0].get("repaired")


@pytest.mark.parametrize(
    ("minutes", "state", "change", "step"),
    [
        (-10, "success", {}, Status.SUCCESS),
        (10, "success", {"origin_run": "unrelated"}, Status.SUCCESS),
        (10, "success", {"origin_run": None}, Status.SUCCESS),
        (10, "success", {"date": "2024-01-30"}, Status.SUCCESS),
        (10, "success", {"missing": ["2024-01-31"]}, Status.SUCCESS),
        (10, "success", {"failed": ["daily bars"]}, Status.SUCCESS),
        (10, "success", {"exit": 2}, Status.SUCCESS),
        (10, "failed", {}, Status.SUCCESS),
        (10, "running", {}, Status.RUNNING),
        (10, "success", {}, Status.SKIPPED),
        (10, "success", {}, Status.FAILED),
    ],
)
def test_inconclusive_repairs_do_not_clear_failure(tmp_path, minutes, state, change, step):
    day = "2024-01-31"
    _record_run(
        tmp_path,
        "sync",
        "update",
        0,
        "failed",
        {"exit": 3, "missing": [day], "failed": ["daily bars"]},
        {},
    )
    _record_run(
        tmp_path,
        "repair",
        "repair",
        minutes,
        state,
        {"origin_run": "sync", "date": day, "exit": 0, **change},
        {"daily bars": Outcome(step)},
    )
    reader = operations.ConsoleJournal(tmp_path / health.RUNS, lock_root=tmp_path)
    (run,) = operations._runs(reader, covered={"daily_bars": {day, "2024-01-30"}})
    assert not run["repaired"]
    assert bool(run["repairs"]) == (minutes > 0 and "origin_run" not in change)


def test_repaired_history_uses_original_day_and_rechecks_pending_symbols(dashboard):
    root = dashboard.lake.root
    day = "2024-01-31"
    _record_run(
        root,
        "first",
        "update",
        0,
        "failed",
        {"exit": 3, "missing": [day], "failed": ["daily bars"]},
        {},
    )
    _record_run(
        root,
        "later",
        "update",
        5,
        "failed",
        {"exit": 3, "missing": [day], "failed": ["daily bars"]},
        {},
    )
    _record_run(
        root,
        "fix",
        "repair",
        10,
        "success",
        {"origin_run": "first", "date": day, "exit": 0},
        {"daily bars": Outcome.success()},
    )
    now = NOW + timedelta(days=1)
    result = operations.status(dashboard.lake, dashboard.journal, now=now)
    assert result["target"] == NOW.date()
    assert [(r["id"], r["repaired"]) for r in result["runs"]] == [("later", False), ("first", True)]
    with dashboard.lake.write("pending") as write:
        coverage.record(write, date.fromisoformat(day), None, {"UNSEEN"})
        write.commit()
    assert not operations.status(dashboard.lake, dashboard.journal, now=now)["runs"][1]["repaired"]


def test_saved_check_and_optional_monitor_are_independent(tmp_path):
    saved = verify.Verification(
        snapshot=7,
        tables=[],
        findings=[verify.as_finding(verify.Check("keys", "fail", "bad"))],
        at=NOW,
    )
    verify.save(saved, tmp_path)
    assert operations._check(tmp_path, 7)["failures"] == 1
    stale = operations._check(tmp_path, 9)
    assert stale["state"] == "stale" and stale["gap"] == 2
    latest = tmp_path / DIRECTORY / "latest.json"
    latest.parent.mkdir()
    latest.write_text(
        json.dumps(
            {
                "day": "2024-01-29",
                "finished": NOW.isoformat(),
                "status": "alert",
                "error": "private",
                "prices": ["private"],
            }
        )
    )
    result = operations._monitor(tmp_path)
    assert result == {"state": "alert", "day": date(2024, 1, 29), "finished": NOW}
    latest.write_text("{}")
    (tmp_path / verify.REPORT).write_text("bad")
    assert operations._monitor(tmp_path)["state"] == "unreadable"
    assert operations._check(tmp_path, 7)["state"] == "unreadable"


def test_automatic_check_progress_and_interruption_do_not_relabel_a_sync(tmp_path):
    journal = health.journal(tmp_path)
    verify.save(verify.Verification(7, [], [], at=NOW), tmp_path)
    with pytest.raises(OSError), journal.run("check") as check:
        assert operations._check(tmp_path, 7, journal)["state"] == "running"
        raise OSError("unavailable")
    assert check.finished
    assert operations._check(tmp_path, 7, journal)["state"] == "interrupted"
    verify.save(verify.Verification(7, [], []), tmp_path)
    assert operations._check(tmp_path, 7, journal)["state"] == "current"
    assert operations._runs(journal) == []


@pytest.mark.anyio
async def test_alert_details_match_attempt_and_never_serve_full_reports(dashboard):
    folder = dashboard.lake.root / DIRECTORY
    folder.mkdir(parents=True)
    latest = folder / "latest.json"
    dated = folder / "2024-01-29.json"
    meta = {"day": "2024-01-29", "finished": NOW.isoformat(), "status": "alert"}
    latest.write_text(json.dumps({**meta, "error": "private"}))
    price = {"symbol": "ABC", "field": "last", "primary": 6, "reference": 7, "delta": -1}
    minute = {
        "symbol": "XYZ",
        "bar_volume": 50,
        "bar_trades": 3,
        "volume_delta": 2,
        "trade_delta": 2,
    }
    report = {
        **meta,
        "snapshot": 31,
        "version": "private",
        "prices": {
            "compared": 8,
            "missing_flags": ["ABC"],
            "stale_flags": ["D"],
            "fields": [{**price, "window": "private", "first_reference_minute": "09:30"}],
        },
        "volume": {
            "applicable": True,
            "compared": 4,
            "differences": [{**minute, "extra": "private"}],
            "eligible_without_bar": ["E"],
            "ohlc_mismatch": ["F"],
        },
    }
    transport = ASGITransport(app=console.create_app(dashboard))
    url = "/api/ops/cross-source"
    async with AsyncClient(transport=transport, base_url="http://localhost") as client:
        assert (await client.get(url)).json() == {"state": "missing"}
        dated.write_text(json.dumps(report))
        response = await client.get(url)
        assert response.headers["cache-control"] == "no-store" and "private" not in response.text
        data = response.json()
        assert data["prices"] == [{**price, "minute": "09:30"}]
        assert data["volume"] == [minute]
        assert data["snapshot"] == 31 and len(data["issues"]) == 4
        assert data["volume_compared"] == 4 and data["price_compared"] == 8
        assert data["finished"] == meta["finished"]
        report["volume"] = {"applicable": False, "differences": []}
        dated.write_text(json.dumps(report))
        assert (await client.get(url)).json()["volume_compared"] is None
        dated.write_text(json.dumps({**report, "finished": (NOW - timedelta(hours=1)).isoformat()}))
        assert (await client.get(url)).json() == {"state": "changed"}
        for bad in ({"symbol": "<script>"}, {"delta": float("nan")}, {"field": "private"}):
            report["prices"]["fields"] = [{**price, **bad}]
            dated.write_text(json.dumps(report))
            assert (await client.get(url)).json() == {"state": "unreadable"}
        latest.write_text(json.dumps({**meta, "status": "incomplete"}))
        assert (await client.get(url)).json()["state"] == "incomplete"


def test_docs_mount_requires_troubleshooting(tmp_path: Path):
    with pytest.raises(ValueError, match="documentation site"):
        console.create_app(SimpleNamespace(title="USEquity"), docs_dir=tmp_path)


@pytest.mark.anyio
async def test_english_site_uses_core_guard_and_replaces_offline_pages(tmp_path):
    path = tmp_path / "operations/troubleshooting"
    path.mkdir(parents=True)
    (path / "index.html").write_text("guide")
    (tmp_path / "index.html").write_text("home")
    app = console.create_app(SimpleNamespace(title="USEquity"), docs_dir=tmp_path)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        assert 'id="docs"' in (await client.get("/ops")).text
        assert (await client.get("/docs/")).text == "home"
        assert (await client.get("/docs/zh/", follow_redirects=True)).text == "home"
        url = "/docs/operations/troubleshooting/"
        assert (await client.get(url)).text == "guide"
        assert (await client.post(url)).status_code == 405
        assert (await client.get(url, headers={"Host": "invalid.example"})).status_code == 403


def test_bad_queue_does_not_hide_recent_sync(dashboard):
    import sqlite3

    root = dashboard.lake.root
    health.journal(root).record(
        "recent", "update", started_at=NOW.isoformat(), status="success", metadata={"exit": 0}
    )
    path = root / health.RUNS
    db = sqlite3.connect(path)
    try:
        db.execute("CREATE TABLE jobs (old_column TEXT)")
    finally:
        db.close()
    before = path.read_bytes()
    result = operations.status(dashboard.lake, dashboard.journal, now=NOW)
    assert result["queue"] is None
    assert result["runs"][0]["id"] == "recent"
    assert path.read_bytes() == before
