"""The daily job: when a tick runs `update`, and what the timer runs, on fake OS surfaces."""

from __future__ import annotations

import hashlib
import plistlib
import subprocess
from datetime import datetime, time
from zoneinfo import ZoneInfo

import pytest

from usequity import health, schedule
from usequity.cli import main
from usequity.diagnostics import verify
from usequity.schedule import daily_network

NEW_YORK = ZoneInfo("America/New_York")


def test_a_day_is_due_from_the_set_new_york_time_whatever_the_local_zone():
    before = datetime(2026, 12, 8, 6, 29, tzinfo=NEW_YORK)
    assert schedule.due(time(6, 30), before) is None
    # 06:30 New York is 13:30 in Helsinki in winter and in summer: no drift.
    for moment in (datetime(2026, 12, 8, 13, 30), datetime(2026, 7, 1, 13, 30)):
        helsinki = moment.replace(tzinfo=ZoneInfo("Europe/Helsinki"))
        assert schedule.due(time(6, 30), helsinki) == moment.date()
    # Late evening in New York is already tomorrow in UTC; the day is New York's.
    late = datetime(2026, 12, 9, 3, 0, tzinfo=ZoneInfo("UTC"))
    assert str(schedule.due(time(6, 30), late)) == "2026-12-08"


def test_each_new_york_day_is_claimed_once(tmp_path):
    morning = datetime(2026, 12, 8, 7, 0, tzinfo=NEW_YORK)
    assert schedule.claim(tmp_path, time(6, 30), morning) == morning.date()
    assert schedule.claim(tmp_path, time(6, 30), morning.replace(hour=23)) is None
    tomorrow = morning.replace(day=9, hour=6, minute=31)
    assert schedule.claim(tmp_path, time(6, 30), tomorrow) == tomorrow.date()
    assert (tmp_path / "logs" / "schedule.json").exists()


def test_a_tick_runs_update_only_when_it_claims_the_day(tmp_path, monkeypatch):
    assert main(["--root", str(tmp_path), "init"]) == 0
    ran = []
    monkeypatch.setattr("usequity.cli._update", lambda args: ran.append(args.root) or 0)
    claims = iter([None, datetime(2026, 12, 8).date()])
    monkeypatch.setattr(schedule, "claim", lambda root, at: next(claims))
    assert main(["--root", str(tmp_path), "schedule", "tick", "--at", "06:30"]) == 0
    assert ran == []
    assert main(["--root", str(tmp_path), "schedule", "tick", "--at", "06:30"]) == 0
    assert ran == [str(tmp_path)]


def test_daily_check_runs_only_after_the_final_attempt(tmp_path, monkeypatch):
    argv = ["--root", str(tmp_path)]
    assert main([*argv, "init"]) == 0
    report = health.Report()
    monkeypatch.setattr("usequity.cli._run_update", lambda *_: report)
    assert main([*argv, "sync"]) == 0
    assert verify.saved(tmp_path) is None

    moment = datetime(2026, 12, 8, 7, tzinfo=NEW_YORK)
    monkeypatch.setattr(daily_network, "_asleep", lambda: False)
    monkeypatch.setattr(daily_network, "_unresolved", lambda hosts: set())
    assert schedule.claim(tmp_path, time(6, 30), moment) == moment.date()
    report.failures.append("sec: getaddrinfo failed")
    with daily_network.worker(moment.date()):
        assert main([*argv, "sync"]) == 3
    assert verify.saved(tmp_path) is None

    journal = health.journal(tmp_path)
    report.failures.clear()

    def failing_check(lake):
        assert journal.runs(job="update")[-1]["status"] == "success"
        bad = verify.as_finding(verify.Check("keys", "fail", "duplicate"))
        return verify.Verification(lake.snapshot(), [], [bad])

    monkeypatch.setattr(verify, "verify", failing_check)
    monkeypatch.setattr(schedule, "claim", lambda root, at: moment.date())
    assert main([*argv, "schedule", "tick"]) == 0
    [check] = journal.runs(job="check")
    assert check["status"] == "failed"
    assert check["metadata"]["origin_run"] == journal.runs(job="update")[-1]["run_id"]
    assert verify.saved(tmp_path)["findings"][0]["check"] == "keys"


def test_daily_check_exception_keeps_prior_report_and_sync_exit(tmp_path, monkeypatch):
    argv = ["--root", str(tmp_path)]
    assert main([*argv, "init"]) == 0
    verify.save(verify.Verification(17, [], []), tmp_path)
    bad = health.Report(failures=["source: HTTP 403"])
    monkeypatch.setattr("usequity.cli._run_update", lambda *_: bad)
    monkeypatch.setattr(schedule, "claim", lambda root, at: datetime.now(NEW_YORK).date())

    def interrupted(lake):
        raise OSError("check interrupted")

    monkeypatch.setattr(verify, "verify", interrupted)
    assert main([*argv, "schedule", "tick"]) == 3
    sync, check = health.journal(tmp_path).runs()
    assert sync["metadata"]["exit"] == 3
    assert check["job"] == "check" and check["status"] == "interrupted"
    assert verify.saved(tmp_path)["snapshot"] == 17


def test_the_timer_ticks_the_lake_every_minute_from_the_lake(tmp_path, monkeypatch):
    root = tmp_path / "lake"
    found = schedule.timer(root, time(7, 5), "/opt/usequity")
    assert found.argv == [
        "/opt/usequity",
        "--root",
        str(root.resolve()),
        "schedule",
        "tick",
        "--at",
        "07:05",
    ]
    assert found.working_directory == str(root.resolve())
    assert found.name != schedule.timer(tmp_path / "elsewhere").name
    found.platform = "darwin"
    agent = plistlib.loads(found.render().encode())
    assert agent["StartCalendarInterval"] == [{"Minute": n} for n in range(60)]
    assert agent["StandardOutPath"] == str(root.resolve() / "logs" / "update.log")
    assert schedule.scheduled_at(found) == "07:05"


def test_install_replaces_the_old_daily_job_and_remove_takes_the_timer_away(tmp_path, monkeypatch):
    monkeypatch.setattr(schedule.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(schedule.sys, "platform", "darwin")
    monkeypatch.setattr(schedule.os, "getuid", lambda: 501, raising=False)
    calls = []
    loaded = [False]

    def system(args, **_kwargs):
        # launchctl print, and the old job's bootout; both modules share subprocess.
        calls.append(args)
        listed = args[1] != "print" or loaded[0]
        return subprocess.CompletedProcess(args, 0 if listed else 1)

    def run(self, argv, *, input=None):
        loaded[0] = argv[1] == "bootstrap" or (loaded[0] and argv[1] != "bootout")
        return b""

    monkeypatch.setattr(subprocess, "run", system)
    monkeypatch.setattr(schedule.Timer, "run", run)
    monkeypatch.setattr(schedule.Timer, "available", lambda self: True)
    root = tmp_path / "lake"
    root.mkdir()
    old = tmp_path / "Library" / "LaunchAgents"
    old.mkdir(parents=True)
    label = f"usequity.update.{hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:8]}"
    (old / f"{label}.plist").write_bytes(b"old")
    found = schedule.install(root, time(6, 30), "/opt/usequity")
    assert not (old / f"{label}.plist").exists()
    assert ["launchctl", "bootout"] in [call[:2] for call in calls]
    assert found.plist.exists() and loaded[0]
    assert schedule.installed(root).argv == found.argv
    moved = schedule.install(root, time(7, 0), "/opt/usequity")
    assert (
        schedule.scheduled_at(schedule.installed(root)) == "07:00" == schedule.scheduled_at(moved)
    )

    def refused(self, argv, *, input=None):
        if argv[1] == "bootstrap" and b"/opt/broken" in self.plist.read_bytes():
            raise schedule.ScheduleError("refused", "refused")
        return run(self, argv, input=input)

    if hasattr(schedule.Timer, "replace"):  # core 0.5
        monkeypatch.setattr(schedule.Timer, "run", refused)
        with pytest.raises(schedule.ScheduleError):
            schedule.install(root, time(8, 0), "/opt/broken")
        assert schedule.installed(root).argv == moved.argv and loaded[0]
    assert schedule.remove(root) is True
    assert schedule.installed(root) is None and schedule.remove(root) is False


def test_schedule_check_reads_the_lake(tmp_path, capsys):
    root = str(tmp_path / "lake")
    assert main(["--root", root, "init"]) == 0
    assert main(["--root", root, "schedule", "check"]) == 0
    assert "readable" in capsys.readouterr().out
    assert main(["--root", str(tmp_path / "none"), "schedule", "check"]) != 0


def test_a_platform_without_a_known_scheduler_says_so(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("equitylake_core.app.schedule.sys.platform", "sunos5")
    for action in ("status", "install", "remove"):
        assert main(["--root", str(tmp_path), "schedule", action]) == 1
        assert "no system scheduler is known on this platform (sunos5)" in capsys.readouterr().out


def test_a_checkout_pins_its_commit_and_names_the_core_as_unpinned(monkeypatch):
    seen = {}
    monkeypatch.setattr(
        schedule,
        "pin",
        lambda package, script, unpinned: seen.update(p=(package, script, unpinned)),
    )
    schedule.pinned()
    assert seen["p"] == ("usequity", "useq", ("equitylake-core",))


@pytest.mark.parametrize("argv", [["/x", "tick"], ["/x", "--at"]])
def test_an_installed_command_without_a_time_shows_none(argv):
    found = schedule.timer(schedule.Path("/tmp/lake"))
    found.argv = argv
    assert schedule.scheduled_at(found) is None
