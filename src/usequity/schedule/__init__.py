"""Running ``useq sync`` once a day without anyone starting it.

One timer per lake, from the core (`equitylake_core.app.schedule`): a launchd
agent on macOS, a Task Scheduler task on Windows, a crontab line on Linux. It
ticks every minute; a tick at or after the set New York time (06:30 by default:
the last session's bars are final and EDGAR has published the previous day's
index) claims the New York day and queues ``sync`` in the lake's job queue
(:mod:`usequity.jobs`), starting the executor that runs it, so each day has one initial run and bounded network retries,
a day the machine slept through runs when it wakes, the time does not
drift with summer time, and an update never collides with a write already
running. Output goes to ``logs/update.log`` in the lake; each run also lands in
the run table, ``logs/runs.sqlite`` (see ``useq status``).

Run from a checkout (an editable install), ``install`` first installs the
checkout's current commit as a uv tool, with the versions its ``uv.lock``
pins, and schedules that: edits made afterwards, committed or not, do not
reach the daily run until ``useq schedule install`` runs again.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from datetime import date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

from equitylake_core.app import install as core_install
from equitylake_core.app.install import InstallError, Pinned, installed_from, pin
from equitylake_core.app.schedule import ScheduleError, Timer, timer_name

from usequity.schedule import daily_network

__all__ = [
    "DEFAULT_AT",
    "InstallError",
    "LOG",
    "Pinned",
    "ScheduleError",
    "check_install",
    "claim",
    "due",
    "install",
    "installed_from",
    "installed_versions",
    "pinned",
    "remove",
    "timer",
]

EASTERN = ZoneInfo("America/New_York")
DEFAULT_AT = time(6, 30)
LOG = Path("logs") / "update.log"
#: Which New York day the scheduled update last claimed.
CLAIMS = Path("logs") / "schedule.json"
JOB = "update"


def command(root: Path, at: time, executable: str) -> list[str]:
    return [executable, "--root", str(root), "schedule", "tick", "--at", f"{at:%H:%M}"]


def timer(root: Path, at: time = DEFAULT_AT, executable: str = "useq") -> Timer:
    """The lake's timer; *at* and *executable* only matter for installing it."""
    root = root.resolve()
    return Timer(
        timer_name("usequity.tick", root),
        command(root, at, executable),
        # Not "/": anything relative to the working directory lands in the lake.
        working_directory=str(root),
        control_lock=Path.home() / ".config" / "usequity" / "scheduler.lock",
        stdout=root / LOG,
        stderr=root / LOG,
    )


def installed(root: Path) -> Timer | None:
    """The lake's timer as installed (its own command and time), or None."""
    found = timer(root)
    argv = found.installed_argv()
    if argv is None:
        return None
    found.argv = argv
    return found


def installed_versions(found: Timer) -> dict[str, str]:
    """Probe the timer's interpreter, which can differ from the current CLI."""
    return {
        name: installed_from(found.argv[0], name) or "unknown"
        for name in ("usequity", "equitylake-core")
    }


def pinned() -> Pinned:
    """The command to schedule: this one, or from a checkout a fixed install of its commit."""
    return pin("usequity", "useq", unpinned=("equitylake-core",))


def due(at: time, now: datetime | None = None) -> date | None:
    """The New York day a tick at *now* should run, or None before *at*."""
    here = (now or datetime.now(EASTERN)).astimezone(EASTERN)
    return here.date() if here.time() >= at else None


def claim(root: Path, at: time, now: datetime | None = None) -> date | None:
    """Claim today's update when it is due and not yet claimed; the day, or None."""
    now = now or datetime.now(EASTERN)
    day = due(at, now)
    if day is None or not daily_network.claim(root, root / CLAIMS, day, now):
        return None
    return day


def install(root: Path, at: time, executable: str) -> Timer:
    """Schedule *executable*; a timer already there stays until the new one is confirmed."""
    wanted = timer(root, at, executable).argv
    found = installed(root) or timer(root, at, executable)
    if hasattr(found, "replace"):
        found.replace(wanted)
    else:  # core 0.4: no way back when the new entry is refused
        if found.argv != wanted:
            found.remove()
            found.argv = wanted
        found.install()
    _remove_daily_job(root)
    return found


def check_install(root: Path, executable: str) -> None:
    """Refuse an *executable* that cannot read the lake at *root*."""
    if hasattr(core_install, "check_command"):  # core 0.5
        core_install.check_command([executable, "--root", str(root.resolve()), "schedule", "check"])


def remove(root: Path) -> bool:
    """Take the lake's timer away; False when there was none."""
    legacy = _remove_daily_job(root)
    found = installed(root)
    if found is None:
        return legacy
    found.remove()
    return True


def _remove_daily_job(root: Path) -> bool:
    """Remove the once-a-day job this module installed before 2026-12-08, if any."""
    label = f"usequity.update.{hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:8]}"
    if sys.platform == "darwin":
        path = Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"
        if not path.exists():
            return False
        subprocess.run(
            ["launchctl", "bootout", f"gui/{os.getuid()}", str(path)], capture_output=True
        )
        path.unlink()
        return True
    if sys.platform.startswith("linux"):
        path = Path.home() / ".config" / "systemd" / "user" / f"{label}.timer"
        if not path.exists():
            return False
        subprocess.run(["systemctl", "--user", "disable", "--now", path.name], capture_output=True)
        path.unlink()
        path.with_suffix(".service").unlink(missing_ok=True)
        subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True)
        return True
    return False


def scheduled_at(found: Timer) -> str | None:
    """The New York time an installed timer runs ``sync`` at, from its command."""
    argv = found.argv
    return argv[argv.index("--at") + 1] if "--at" in argv[:-1] else None
