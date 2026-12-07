"""The daily job: what it runs and when, without touching the machine's real scheduler."""

from __future__ import annotations

import plistlib
import sys
import time as time_module
from datetime import datetime, time
from zoneinfo import ZoneInfo

import pytest

from usequity import schedule


@pytest.mark.skipif(not hasattr(time_module, "tzset"), reason="no tzset on Windows")
def test_new_york_morning_in_another_zone(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Helsinki")
    import time as clock

    clock.tzset()
    try:
        winter = datetime(2026, 11, 17, 12, tzinfo=ZoneInfo("America/New_York"))
        assert schedule.local_time(time(6, 30), winter) == time(13, 30)
        summer = datetime(2026, 7, 1, 12, tzinfo=ZoneInfo("America/New_York"))
        assert schedule.local_time(time(6, 30), summer) == time(13, 30)
    finally:
        monkeypatch.delenv("TZ")
        clock.tzset()


@pytest.mark.skipif(sys.platform != "darwin", reason="launchd")
def test_install_writes_one_agent_per_lake_and_remove_takes_it_away(tmp_path, monkeypatch):
    monkeypatch.setattr(schedule.Path, "expanduser", lambda self: tmp_path / str(self).lstrip("~/"))
    calls = []

    class Done:
        returncode = 0
        stdout = stderr = ""

    monkeypatch.setattr(schedule.subprocess, "run", lambda args, **kw: calls.append(args) or Done())
    monkeypatch.setattr(schedule, "_executable", lambda: "/opt/usequity")
    root = tmp_path / "lake"
    root.mkdir()
    job = schedule.install(root, time(6, 30))
    agent = plistlib.loads(job.path.read_bytes())
    assert agent["ProgramArguments"] == ["/opt/usequity", "--root", str(root.resolve()), "update"]
    assert agent["StandardOutPath"].endswith("logs/update.log")
    assert agent["WorkingDirectory"] == str(root.resolve())
    assert (root / "logs").is_dir()
    assert ["launchctl", "bootstrap"] == calls[-1][:2]
    other = schedule.job(tmp_path / "elsewhere")
    assert other.label != job.label
    assert schedule.remove(root) is not None and not job.path.exists()
    assert schedule.remove(root) is None


def test_a_checkout_schedules_a_fixed_install_of_its_commit(tmp_path, monkeypatch):
    command = schedule.tool_install("uv", tmp_path, "abc123", tmp_path / "constraints.txt")
    assert command[:4] == ["uv", "tool", "install", "--force"]
    assert command[command.index("--constraints") + 1] == str(tmp_path / "constraints.txt")
    assert command[-1] == f"usequity @ git+{tmp_path.resolve().as_uri()}@abc123"

    monkeypatch.setattr(schedule.versions, "editable", lambda: None)
    monkeypatch.setattr(schedule, "_executable", lambda: "/opt/usequity")
    assert schedule.pin() == schedule.Pinned("/opt/usequity")  # already a fixed install


def test_windows_is_told_what_to_run_instead(tmp_path, monkeypatch, capsys):
    from usequity.cli import main

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(schedule, "_executable", lambda: "C:/usequity.exe")
    assert not schedule.supported()
    with pytest.raises(schedule.ScheduleError, match="unsupported on this platform"):
        schedule.job(tmp_path)
    for action, code in (("status", 1), ("install", 1), ("remove", 0)):
        assert main(["--root", str(tmp_path), "schedule", action]) == code
        out = capsys.readouterr().out
        assert "unsupported on this platform (win32)" in out
        assert f"C:/usequity.exe --root {tmp_path.resolve()} update" in out
