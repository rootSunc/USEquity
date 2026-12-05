"""What the lake holds against what it owes, and how its scheduled updates went.

Each fetched dataset declares its coverage (``spec.py``): daily bars owe a
row per session from 2016; datasets refreshed as a whole owe a refresh per
day or per week. The core's planner compares that with what is stored, so
"is this lake current?" has one answer, used by ``update`` to decide what is
due and by ``status`` to report it.

Every ``update`` appends one line to ``logs/runs.jsonl`` in the lake.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import polars as pl
from equitylake_core.coverage import attempted, label
from equitylake_core.lake import Commit, Lake
from equitylake_core.plan import Plan, Scope, plan

from usequity.market import LakeCalendar

RUNS = Path("logs") / "runs.jsonl"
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


def record_run(lake: Lake, run: Run) -> None:
    path = lake.root / RUNS
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "started": run.started.isoformat(timespec="seconds"),
        "finished": run.finished.isoformat(timespec="seconds"),
        "exit": run.exit,
        "snapshots": run.snapshots,
        "missing": run.missing,
        "notes": run.notes,
        "failed": run.failed,
    }
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")


def runs(lake: Lake, last: int = 5) -> list[dict]:
    """The latest *last* recorded runs, oldest first."""
    path = lake.root / RUNS
    if not path.is_file():
        return []
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [json.loads(line) for line in lines[-last:]]
