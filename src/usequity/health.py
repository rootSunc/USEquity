"""What the lake holds against what it owes, and how its scheduled updates went.

Each fetched dataset declares its coverage (``spec.py``): daily bars owe a
row per session from 2016; datasets refreshed as a whole owe a refresh per
day or per week. The core's planner compares that with what is stored, so
"is this lake current?" has one answer, used by ``update`` to decide what is
due and by ``status`` to report it.

Every ``update`` appends a line to ``logs/runs.jsonl`` in the lake when it
starts (with the code it runs) and another when it ends. A start with no end
is a run that was killed or is still going: :func:`runs` tells them apart by
whether its process is alive.
"""

from __future__ import annotations

import json
import os
import sys
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import polars as pl
from equitylake_core.coverage import attempted, label
from equitylake_core.lake import Commit, Lake
from equitylake_core.plan import Plan, Scope, plan

from usequity.market import LakeCalendar

RUNS = Path("logs") / "runs.jsonl"
#: No update runs this long; a start older than this without an end was cut off.
RUN_LIMIT = timedelta(hours=24)
#: Bars of a session are asked for this long after its close.
SETTLE = timedelta(minutes=30)
#: How far back a due check looks; a refreshed dataset owes only its latest cell anyway.
RECENT = timedelta(days=21)


@dataclass
class Report:
    """What an update did."""

    commits: list[Commit] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    #: Sessions that still owe bars or official closes after the update.
    missing: list[date] = field(default_factory=list)
    #: Steps that failed, each with its traceback; the other steps still ran.
    failures: list[str] = field(default_factory=list)
    requests: dict[str, int] = field(default_factory=dict)


def final_session(lake: Lake, now: datetime) -> date | None:
    """The last session whose bars can be had at *now*: closed, and settled for ``SETTLE``."""
    calendar = Lake.load(lake, "trading_calendar", columns=["date", "close_at"])
    closed = calendar.filter(pl.col("close_at") + SETTLE <= now)
    return closed["date"].max() if closed.height else None


def coverage(
    lake: Lake,
    *,
    now: datetime | None = None,
    start: date | None = None,
    datasets: tuple[str, ...] | None = None,
) -> Plan | None:
    """The state of every owed cell from *start* (2016) to the last final session."""
    moment = now or datetime.now(UTC)
    end = final_session(lake, moment)
    if end is None:
        return None
    scope = Scope(start or date(2016, 1, 4), end, datasets=datasets)
    return plan(lake, scope, now=moment, calendar=LakeCalendar(lake))


def due(lake: Lake, dataset: str, now: datetime) -> bool:
    """Whether *dataset* owes anything at *now*: a refresh, or a recent session."""
    end = final_session(lake, now)
    if end is None:
        return False
    found = coverage(lake, now=now, start=end - RECENT, datasets=(dataset,))
    return found is not None and found.counts()[dataset]["gap"] > 0


def refreshed_on(lake: Lake, dataset: str) -> date | None:
    """The last day *dataset* was refreshed: written, or asked for and found unchanged."""
    revisions = lake.revisions(dataset)
    moments = [revisions[-1]["committed_at"]] if revisions else []
    with lake.catalog() as catalog:
        tried = attempted(catalog, dataset)
    confirmed = tried.filter(pl.col("outcome") != "partial")["at"].max()
    if confirmed is not None:
        moments.append(confirmed)
    return max(moments).date() if moments else None


def refreshed_label(day: date) -> str:
    """The period a refresh records itself under when it found nothing new."""
    return label("day", day)


@dataclass(frozen=True)
class Run:
    started: datetime
    finished: datetime
    exit: int
    snapshots: int
    missing: list[str]
    notes: int
    #: Steps that failed (their tracebacks are in logs/update.log).
    failed: list[str] = field(default_factory=list)


def start_run(lake: Lake, started: datetime, code: dict[str, str]) -> str:
    """Record that a run began, before it does anything; returns its id."""
    run = uuid.uuid4().hex[:12]
    _append(
        lake,
        {
            "event": "started",
            "run": run,
            "started": started.isoformat(timespec="seconds"),
            "pid": os.getpid(),
            "code": code,
        },
    )
    return run


def record_run(lake: Lake, run: Run, run_id: str | None = None) -> None:
    entry = {
        "event": "finished",
        "run": run_id,
        "started": run.started.isoformat(timespec="seconds"),
        "finished": run.finished.isoformat(timespec="seconds"),
        "exit": run.exit,
        "snapshots": run.snapshots,
        "missing": run.missing,
        "notes": run.notes,
        "failed": run.failed,
    }
    _append(lake, entry)


def _append(lake: Lake, entry: dict) -> None:
    path = lake.root / RUNS
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")


def _alive(pid: object) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    if sys.platform == "win32":
        # os.kill(pid, 0) would end the process on Windows.
        from equitylake_core.windows_process import pid_alive

        return pid_alive(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def runs(lake: Lake, last: int = 5) -> list[dict]:
    """The latest *last* runs, oldest first, a start and its end as one.

    A run that started and never ended has ``exit`` None and ``state``
    ``running`` while its process lives, else ``interrupted``. Lines from
    before runs recorded their start are runs that ended.
    """
    path = lake.root / RUNS
    if not path.is_file():
        return []
    found: list[dict] = []
    by_id: dict[str, dict] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        entry = json.loads(line)
        event = entry.pop("event", "finished")
        run_id = entry.get("run")
        if event == "started":
            entry.update(exit=None, snapshots=0, missing=[], notes=0, failed=[])
            found.append(entry)
            if run_id:
                by_id[run_id] = entry
            continue
        began = by_id.pop(run_id, None) if run_id else None
        if began is None:
            found.append(entry)
        else:
            began.update(entry)
    for entry in found:
        if "finished" in entry:
            entry["state"] = "ended"
        else:
            # A day on, a live pid is another process that reused the number.
            recent = datetime.fromisoformat(entry["started"]) > datetime.now(UTC) - RUN_LIMIT
            entry["state"] = "running" if recent and _alive(entry.get("pid")) else "interrupted"
    return found[-last:]
