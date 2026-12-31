"""One independent reader per lake. Never advance over an unverified session."""

from __future__ import annotations

import json
import os
import sys
import tempfile
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

from equitylake_core.app.schedule import Timer, timer_name
from equitylake_core.lock import LockLevel, LockUnavailable, file_lock
from equitylake_core.source import Fetcher, FetchError

from usequity import access, config, jobs, open_lake, versions
from usequity.calendar import EASTERN, sessions
from usequity.monitor import checks
from usequity.monitor.feeds import Incomplete, require

DIRECTORY = Path("logs/cross-source")
AT = time(7, 30)
EXIT = {"clear": 0, "alert": 1, "incomplete": 2}


def interpreter_error(executable: str) -> str | None:
    """Check the path saved in a timer without executing a registered command."""
    path = Path(executable)
    if not path.is_absolute() or not path.is_file() or not os.access(path, os.X_OK):
        return "Monitor interpreter is missing or not executable"
    # A virtual environment's python often links to a shared base interpreter.
    # Resolve directory aliases, but keep the environment that owns the link.
    for location in (path.parent, path.parent.resolve(), path.resolve().parent):
        if any(
            parent.name.casefold() == "usequity" and parent.parent.name.casefold() == "tool-pins"
            for parent in location.parents
        ):
            return "Daily sync upgrades can delete this interpreter. Use a separate environment."
    return None


def timer(root: Path, since: date) -> Timer:
    root = root.resolve()
    log = root / DIRECTORY / "monitor.log"
    return Timer(
        timer_name("usequity.cross-source", root),
        [
            sys.executable,
            "-I",
            "-m",
            "usequity.monitor",
            "--root",
            str(root),
            "tick",
            "--since",
            str(since),
        ],
        working_directory=str(root),
        control_lock=Path.home() / ".config/usequity/scheduler.lock",
        stdout=log,
        stderr=log,
    )


def save(path: Path, data):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as out:
        temp = Path(out.name)
        try:
            json.dump(data, out, allow_nan=False, indent=2)
            out.flush()
            os.fsync(out.fileno())
        except BaseException:
            out.close()
            temp.unlink(missing_ok=True)
            raise
    temp.replace(path)


def summary(report):
    p = report.get("prices", {})
    v = report.get("volume", {})
    return dict(
        day=report["day"],
        status=report["status"],
        finished=report["finished"],
        symbols=p.get("symbols"),
        fields=len(p["fields"]) if p else None,
        opening_fields=p.get("opening_fields", 0 if not p.get("fields") else None) if p else None,
        first_minutes=p.get("first_minutes"),
        opening_check=p.get("opening_check"),
        preopen_comparable=p.get("preopen_comparable"),
        preopen_fields=p.get("preopen_fields", 0 if not p.get("fields") else None) if p else None,
        flag_disagreements=len(p["missing_flags"]) + len(p["stale_flags"]) if p else None,
        compared_1542=v.get("compared"),
        differences_1542=len(v["differences"]) if v else None,
        material_differences_1542=len(checks.material_volume_differences(v)) if v else None,
        shares_1542=v.get("volume_delta"),
        trades_1542=v.get("trade_delta"),
        ohlc_mismatch_1542=len(v.get("ohlc_mismatch", [])) if v.get("applicable") else None,
        overlap=report.get("overlap"),
        error=report.get("error"),
    )


def run(root, session, client=None):
    """Publish a dated result. Failed attempts never create a completion file."""
    day = str(session.day)
    folder = root / DIRECTORY
    report = {"day": day, "started": datetime.now(UTC).isoformat(), "version": versions.running()}
    try:
        require(not jobs.active(root), "update or maintenance active")
        if client is None:
            policies = access.policies(root)
            require({"alpaca", "massive"} <= policies.keys(), "required data source unavailable")
            client = Fetcher(
                {n: policies[n] for n in ("alpaca", "massive")}, pacing=config.pacing_path()
            )
        checks.inspect(open_lake(root), session, client, report)
        report["status"] = "alert" if checks.alerted(report) else "clear"
    except Exception as exc:
        # Never put URLs, authentication headers, response bodies or tokens in logs.
        report["status"] = "incomplete"
        reason = type(exc).__name__
        if isinstance(exc, FetchError):
            reason = f"{exc.request.source} HTTP {exc.status}" if exc.status else exc.request.source
        elif isinstance(exc, Incomplete):
            reason = str(exc)
        report["error"] = reason
    finished = datetime.now(UTC)
    report["finished"] = finished.isoformat()
    retry = folder / f"{day}.retry"
    if report["status"] == "incomplete":
        report["retry_after"] = (finished + timedelta(minutes=30)).isoformat()
        save(retry, report)
    else:
        save(folder / f"{day}.json", report)
        retry.unlink(missing_ok=True)
    view = summary(report)
    save(folder / "latest.json", view)
    return view


def owed(since, now):
    """At 07:30 New York the preceding trading day is due, even after sleep."""
    local = now.astimezone(EASTERN)
    end = local.date() - timedelta(days=1 if local.time() >= AT else 2)
    return sessions(since, end)


def tick(root: Path, since: date, now: datetime, *, client=None):
    folder = root / DIRECTORY
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        with file_lock(folder / "monitor.lock", timeout=0, level=LockLevel.EXECUTOR):
            files = {p.name for p in folder.iterdir()}
            for session in owed(since, now):
                if f"{session.day}.json" in files:
                    continue
                retry = folder / f"{session.day}.retry"
                if retry.name in files:
                    deadline = datetime.fromisoformat(json.loads(retry.read_bytes())["retry_after"])
                    if now < deadline:
                        continue
                return run(root, session, client)
    except LockUnavailable:
        # Another invocation owns the pass. It will publish the outcome.
        return None
    return None
