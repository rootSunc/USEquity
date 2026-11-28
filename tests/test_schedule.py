"""The daily job: what it runs and when, without touching the machine's real scheduler."""

from __future__ import annotations

import plistlib
import sys
from datetime import datetime, time
from zoneinfo import ZoneInfo

import pytest

from usequity import schedule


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
