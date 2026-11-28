"""Running ``usequity update`` every day without anyone starting it.

One job per lake, at a time of day in New York: by 06:30 Eastern the last
session's bars are final and EDGAR has published the previous day's index.
macOS gets a launchd agent and Linux a systemd user timer; both run a job the
machine slept through when it wakes. Output goes to ``logs/update.log`` in
the lake; each run also lands in ``logs/runs.jsonl`` (see ``usequity status``).
"""

from __future__ import annotations

import hashlib
import os
import plistlib
import shutil
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")
DEFAULT_AT = time(6, 30)
LOG = Path("logs") / "update.log"


class ScheduleError(RuntimeError):
    """The job cannot be installed or removed here."""


@dataclass(frozen=True)
class Job:
    label: str
    #: The file that defines the job (plist, or the timer unit).
    path: Path
    command: list[str]
    #: Local wall-clock time it runs at (macOS), or the Eastern time (Linux).
    at: str


def _label(root: Path) -> str:
    digest = hashlib.sha256(str(root).encode()).hexdigest()[:8]
    return f"usequity.update.{digest}"


def _executable() -> str:
    """The ``usequity`` script of this installation, as an absolute path."""
    here = Path(sys.argv[0]).resolve()
    if here.name == "usequity" and here.is_file():
        return str(here)
    found = shutil.which("usequity")
    if found is None:
        raise ScheduleError("cannot find the usequity command to schedule")
    return str(Path(found).resolve())


def command(root: Path) -> list[str]:
    return [_executable(), "--root", str(root), "update"]


def local_time(at: time, now: datetime | None = None) -> time:
    """*at* in New York, as this machine's wall clock shows it today.

    launchd only knows local time, so the job drifts by an hour for the few
    weeks a year when New York and here are not both on (or off) summer time.
    """
    today = (now or datetime.now(EASTERN)).astimezone(EASTERN).date()
    moment = datetime.combine(today, at, EASTERN).astimezone()
    return moment.time().replace(second=0, microsecond=0)


def job(root: Path, at: time = DEFAULT_AT) -> Job:
    root = root.resolve()
    label = _label(root)
    if sys.platform == "darwin":
        path = Path("~/Library/LaunchAgents").expanduser() / f"{label}.plist"
        shown = local_time(at)
        return Job(label, path, command(root), f"{shown:%H:%M} local ({at:%H:%M} New York)")
    if sys.platform.startswith("linux"):
        path = Path("~/.config/systemd/user").expanduser() / f"{label}.timer"
        return Job(label, path, command(root), f"{at:%H:%M} New York")
    raise ScheduleError(
        "scheduling is built in for macOS and Linux; elsewhere run this daily: "
        + " ".join(command(root))
    )


def install(root: Path, at: time = DEFAULT_AT) -> Job:
    found = job(root, at)
    log = root.resolve() / LOG
    log.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "darwin":
        shown = local_time(at)
        definition = {
            "Label": found.label,
            "ProgramArguments": found.command,
            "StartCalendarInterval": {"Hour": shown.hour, "Minute": shown.minute},
            # Not "/": anything relative to the working directory lands in the lake.
            "WorkingDirectory": str(root.resolve()),
            "StandardOutPath": str(log),
            "StandardErrorPath": str(log),
            "ProcessType": "Background",
        }
        found.path.parent.mkdir(parents=True, exist_ok=True)
        domain = f"gui/{os.getuid()}"
        subprocess.run(["launchctl", "bootout", domain, str(found.path)], capture_output=True)
        found.path.write_bytes(plistlib.dumps(definition))
        _run(["launchctl", "bootstrap", domain, str(found.path)])
        return found
    service = found.path.with_suffix(".service")
    found.path.parent.mkdir(parents=True, exist_ok=True)
    quoted = " ".join(f'"{part}"' for part in found.command)
    service.write_text(
        "[Unit]\nDescription=usequity daily update\n\n"
        f"[Service]\nType=oneshot\nWorkingDirectory={root.resolve()}\n"
        f"ExecStart=/bin/sh -c '{quoted} >> \"{log}\" 2>&1'\n",
        encoding="utf-8",
    )
    found.path.write_text(
        "[Unit]\nDescription=usequity daily update\n\n"
        f"[Timer]\nOnCalendar=*-*-* {at:%H:%M}:00 America/New_York\nPersistent=true\n\n"
        "[Install]\nWantedBy=timers.target\n",
        encoding="utf-8",
    )
    _run(["systemctl", "--user", "daemon-reload"])
    _run(["systemctl", "--user", "enable", "--now", found.path.name])
    return found


def remove(root: Path) -> Job | None:
    found = job(root)
    if not found.path.exists():
        return None
    if sys.platform == "darwin":
        subprocess.run(
            ["launchctl", "bootout", f"gui/{os.getuid()}", str(found.path)], capture_output=True
        )
        found.path.unlink()
        return found
    subprocess.run(
        ["systemctl", "--user", "disable", "--now", found.path.name], capture_output=True
    )
    found.path.unlink()
    found.path.with_suffix(".service").unlink(missing_ok=True)
    _run(["systemctl", "--user", "daemon-reload"])
    return found


def installed(root: Path) -> tuple[Job, bool]:
    """The job for *root*, and whether it is installed and loaded."""
    found = job(root)
    if not found.path.exists():
        return found, False
    if sys.platform == "darwin":
        probe = ["launchctl", "print", f"gui/{os.getuid()}/{found.label}"]
    else:
        probe = ["systemctl", "--user", "is-enabled", found.path.name]
    return found, subprocess.run(probe, capture_output=True).returncode == 0


def _run(arguments: list[str]) -> None:
    done = subprocess.run(arguments, capture_output=True, text=True)
    if done.returncode != 0:
        raise ScheduleError(f"{' '.join(arguments)}: {(done.stderr or done.stdout).strip()}")
