"""The daily job: when a tick runs `update`, and what the timer runs, on fake OS surfaces."""

from __future__ import annotations

import hashlib
import plistlib
import subprocess
from datetime import datetime, time
from zoneinfo import ZoneInfo

import pytest

from usequity import schedule
from usequity.cli import main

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
    assert ["launchctl", "bootout"] == calls[0][:2]
    assert found.plist.exists() and loaded[0]
    assert schedule.installed(root).argv == found.argv
    moved = schedule.install(root, time(7, 0), "/opt/usequity")
    assert (
        schedule.scheduled_at(schedule.installed(root)) == "07:00" == schedule.scheduled_at(moved)
    )
    assert schedule.remove(root) is True
    assert schedule.installed(root) is None and schedule.remove(root) is False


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
    assert seen["p"] == ("usequity", "usequity", ("equitylake-core",))


@pytest.mark.parametrize("argv", [["/x", "tick"], ["/x", "--at"]])
def test_an_installed_command_without_a_time_shows_none(argv):
    found = schedule.timer(schedule.Path("/tmp/lake"))
    found.argv = argv
    assert schedule.scheduled_at(found) is None
