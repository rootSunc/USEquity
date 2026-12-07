"""Running ``usequity update`` every day without anyone starting it.

One job per lake, at a time of day in New York: by 06:30 Eastern the last
session's bars are final and EDGAR has published the previous day's index.
macOS gets a launchd agent and Linux a systemd user timer; both run a job the
machine slept through when it wakes. Elsewhere (Windows) ``install`` refuses
and says what to give the system's own scheduler. Output goes to ``logs/update.log`` in
the lake; each run also lands in ``logs/runs.jsonl`` (see ``usequity status``).

Run from a checkout (an editable install), ``install`` first installs the
checkout's current commit as a uv tool, with the versions its ``uv.lock``
pins, and schedules that: edits made afterwards, committed or not, do not
reach the daily run until ``usequity schedule install`` runs again.
"""

from __future__ import annotations

import hashlib
import os
import plistlib
import shutil
import subprocess
import sys
import tarfile
import tempfile
from dataclasses import dataclass
from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

from usequity import versions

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


def command(root: Path, executable: str | None = None) -> list[str]:
    return [executable or _executable(), "--root", str(root), "update"]


@dataclass(frozen=True)
class Pinned:
    #: The ``usequity`` script the job runs.
    executable: str
    #: The commit installed for it; None when this installation is not a checkout.
    commit: str | None = None
    #: The checkout had uncommitted changes, which the installed copy leaves out.
    edits: bool = False


def _git(checkout: Path, *arguments: str) -> str:
    done = subprocess.run(["git", "-C", str(checkout), *arguments], capture_output=True, text=True)
    if done.returncode != 0:
        raise ScheduleError(f"git {arguments[0]} in {checkout}: {done.stderr.strip()}")
    return done.stdout


def tool_install(uv: str, checkout: Path, commit: str, constraints: Path) -> list[str]:
    """The ``uv tool install`` of *commit* of *checkout*, held to *constraints*."""
    return [
        uv,
        "tool",
        "install",
        "--force",
        "--python",
        f"{sys.version_info.major}.{sys.version_info.minor}",
        "--constraints",
        str(constraints),
        f"usequity @ git+{checkout.resolve().as_uri()}@{commit}",
    ]


def pin() -> Pinned:
    """The command to schedule: this one, or from a checkout a fixed install of its commit."""
    checkout = versions.editable()
    if checkout is None:
        return Pinned(_executable())
    uv = shutil.which("uv")
    if uv is None:
        raise ScheduleError(
            "uv is needed to install a fixed copy of this checkout for the schedule"
        )
    commit = _git(checkout, "rev-parse", "HEAD").strip()
    edits = bool(_git(checkout, "status", "--porcelain", "--untracked-files=no").strip())
    with tempfile.TemporaryDirectory() as scratch:
        tree = Path(scratch) / "tree"
        archive = Path(scratch) / "tree.tar"
        _git(checkout, "archive", "--format=tar", "-o", str(archive), commit)
        with tarfile.open(archive) as bundle:
            bundle.extractall(tree, filter="data")
        constraints = Path(scratch) / "constraints.txt"
        # The commit's lock, not the working tree's; the core comes from its pinned source.
        _run(
            [
                uv,
                "export",
                "--frozen",
                "--no-dev",
                "--no-emit-project",
                "--no-emit-package",
                "equitylake-core",
                "--no-hashes",
                "--project",
                str(tree),
                "-o",
                str(constraints),
            ]
        )
        _run(tool_install(uv, checkout, commit, constraints))
    tools = Path(_run([uv, "tool", "dir"]).strip())
    executable = tools / "usequity" / "bin" / "usequity"
    if not executable.is_file():
        raise ScheduleError(f"uv installed usequity, but {executable} is not there")
    return Pinned(str(executable), commit[:12], edits)


def local_time(at: time, now: datetime | None = None) -> time:
    """*at* in New York, as this machine's wall clock shows it today.

    launchd only knows local time, so the job drifts by an hour for the few
    weeks a year when New York and here are not both on (or off) summer time.
    """
    today = (now or datetime.now(EASTERN)).astimezone(EASTERN).date()
    moment = datetime.combine(today, at, EASTERN).astimezone()
    return moment.time().replace(second=0, microsecond=0)


def supported() -> bool:
    """Whether this platform has a scheduler ``install`` knows: launchd or systemd."""
    return sys.platform == "darwin" or sys.platform.startswith("linux")


def unsupported(root: Path) -> str:
    """What to say where :func:`supported` is false, with what to run instead."""
    try:
        run = command(root.resolve())
    except ScheduleError:
        run = ["usequity", "--root", str(root.resolve()), "update"]
    return (
        f"scheduling is unsupported on this platform ({sys.platform}); "
        f"have the system's scheduler run this daily: {' '.join(run)}"
    )


def job(root: Path, at: time = DEFAULT_AT, executable: str | None = None) -> Job:
    if not supported():
        raise ScheduleError(unsupported(root))
    root = root.resolve()
    label = _label(root)
    if sys.platform == "darwin":
        path = Path("~/Library/LaunchAgents").expanduser() / f"{label}.plist"
        shown = local_time(at)
        return Job(
            label, path, command(root, executable), f"{shown:%H:%M} local ({at:%H:%M} New York)"
        )
    path = Path("~/.config/systemd/user").expanduser() / f"{label}.timer"
    return Job(label, path, command(root, executable), f"{at:%H:%M} New York")


def install(root: Path, at: time = DEFAULT_AT, executable: str | None = None) -> Job:
    found = job(root, at, executable)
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


def scheduled_command(found: Job) -> list[str] | None:
    """What the installed job runs, read back from its definition."""
    if not found.path.exists():
        return None
    if found.path.suffix == ".plist":
        return list(plistlib.loads(found.path.read_bytes()).get("ProgramArguments") or []) or None
    service = found.path.with_suffix(".service")
    for line in service.read_text(encoding="utf-8").splitlines() if service.exists() else []:
        if line.startswith("ExecStart="):
            return [line.removeprefix("ExecStart=")]
    return None


def installed_from(executable: str) -> str | None:
    """The version and commit of the usequity that *executable* runs."""
    python = Path(executable).parent / "python"
    if not python.is_file():
        return None
    done = subprocess.run(
        [
            str(python),
            "-c",
            "from usequity.versions import installed; print(installed('usequity'))",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    return done.stdout.strip() or None if done.returncode == 0 else None


def _run(arguments: list[str]) -> str:
    done = subprocess.run(arguments, capture_output=True, text=True)
    if done.returncode != 0:
        raise ScheduleError(f"{' '.join(arguments)}: {(done.stderr or done.stdout).strip()}")
    return done.stdout
