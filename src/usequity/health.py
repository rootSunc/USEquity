"""What the lake holds against what it owes, and how its scheduled updates went.

Each fetched dataset declares its coverage (``spec.py``): daily bars owe a
row per session from 2016; datasets refreshed as a whole owe a refresh per
day or per week. The core's planner compares that with what is stored, so
"is this lake current?" has one answer, used by ``update`` to decide what is
due and by ``status`` to report it.

Every ``update`` is a run in the core's run table (`equitylake_core.app.journal`)
at ``logs/runs.sqlite``: recorded before it starts (with the code it runs), each
step with its status, and closed when it ends. A run that was killed reads as
``interrupted``: the core tells it from a live one by the run lock it held.
Lakes that kept the earlier ``logs/runs.jsonl`` move it in with
``useq upgrade --apply`` (:func:`import_run_log`).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import polars as pl
from equitylake_core.app.journal import Journal
from equitylake_core.app.steps import Outcome, Status
from equitylake_core.coverage import attempted, label, lost, lost_summary
from equitylake_core.lake import Commit, Lake
from equitylake_core.plan import Plan, Scope, plan

from usequity.market import LakeCalendar

RUNS = Path("logs") / "runs.sqlite"
#: The run log before the run table (until 2026-12-08).
RUN_LOG = Path("logs") / "runs.jsonl"
#: Bars of a session are asked for this long after its close.
SETTLE = timedelta(minutes=30)
#: How far back a due check looks; a refreshed dataset owes only its latest cell anyway.
RECENT = timedelta(days=21)


@dataclass
class Report:
    """What an update did."""

    commits: list[Commit] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    #: Sessions still missing bars, closes or short volume after the update.
    missing: list[date] = field(default_factory=list)
    #: Steps that failed, each with its traceback; the other steps still ran.
    failures: list[str] = field(default_factory=list)
    requests: dict[str, int] = field(default_factory=dict)
    #: How each step of an update ended, by step name.
    outcomes: dict[str, Outcome] = field(default_factory=dict)
    #: Logical documents, not HTTP attempts. Current XML and each backlog are separate.
    insider_xml: dict[str, dict[str, int]] = field(default_factory=dict)


def completed_files(lake: Lake, dataset: str) -> set[str]:
    """Provider package names, excluding planner cells cleared by a withdrawal."""
    with lake.catalog() as catalog:
        checks = attempted(catalog, dataset)
    return set(
        checks.filter(
            (pl.col("outcome") == "complete") & ~pl.col("run").str.starts_with("mark-lost-")
        )["period"]
    )


def lost_periods(lake: Lake, *datasets: str) -> set[str]:
    """Active exclusions, shared across datasets delivered in a single request."""
    with lake.catalog() as catalog:
        return {period for name in datasets for period in lost(attempted(catalog, name))["period"]}


def loss_notes(lake: Lake) -> list[str]:
    """The same live ledger explanations for status, check and the console."""
    with lake.catalog() as catalog:
        losses = lost_summary(catalog)
    return [
        f"{name}: {count:,} lost ({first}..{last}) — {reason}"
        for name, reason, first, last, count, _ in losses.iter_rows()
    ]


def final_session(lake: Lake, now: datetime) -> date | None:
    """The last session whose bars can be had at *now*: closed, and settled for ``SETTLE``."""
    calendar = Lake.load(lake, "trading_calendar", columns=["trade_date", "close_at"])
    if now.tzinfo is None:
        raise ValueError("the session cutoff needs a time zone")
    closed = calendar.filter(pl.col("close_at") + SETTLE <= now.astimezone(UTC))
    return closed["trade_date"].max() if closed.height else None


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
    return plan(lake, scope, now=moment.astimezone(UTC), calendar=LakeCalendar(lake))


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


def journal(root: Path) -> Journal:
    """The lake's run table."""
    return Journal(Path(root) / RUNS, lock_root=Path(root))


def runs(lake: Lake, last: int = 5) -> list[dict]:
    """The latest *last* runs, oldest first, each with what it recorded when it ended.

    ``status`` is the core's word (``running``, ``interrupted`` for one that
    died, else how it ended); ``started``, ``exit``, ``snapshots``,
    ``missing``, ``notes`` and ``failed`` come from the run's metadata.
    """
    found = []
    for run in journal(lake.root).runs(last):
        extra = run["metadata"]
        found.append(
            {
                **run,
                "started": run["started_at"],
                "exit": extra.get("exit"),
                "snapshots": extra.get("snapshots", 0),
                "missing": extra.get("missing", []),
                "notes": extra.get("notes", 0),
                "failed": extra.get("failed", []),
            }
        )
    return found


def run_status(exit_code: int | None) -> Status:
    """The core status of a run that ended with *exit_code* (None: still going)."""
    if exit_code is None:
        return Status.RUNNING
    return {0: Status.SUCCESS, 2: Status.DEGRADED}.get(exit_code, Status.FAILED)


def import_run_log(root: Path, *, apply: bool = False) -> dict:
    """Move ``logs/runs.jsonl`` into the run table; the file is kept as ``runs.jsonl.imported``."""
    path = Path(root) / RUN_LOG
    if not path.is_file():
        return {"runs": 0, "affected": 0}
    entries: list[dict] = []
    by_id: dict[str, dict] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        entry = json.loads(line)
        event = entry.pop("event", "finished")
        run_id = entry.get("run")
        if event == "started":
            entries.append(entry)
            if run_id:
                by_id[run_id] = entry
            continue
        began = by_id.pop(run_id, None) if run_id else None
        if began is None:
            entries.append(entry)
        else:
            began.update(entry)
    if not apply:
        return {"runs": len(entries), "affected": len(entries)}
    table = journal(root)
    known = {run["run_id"] for run in table.runs(last=1_000_000)}
    for number, entry in enumerate(entries):
        run_id = entry.get("run") or f"log{number:06d}"
        if run_id in known:
            continue
        exit_code = entry.get("exit")
        table.record(
            run_id,
            "update",
            started_at=entry["started"],
            status=run_status(exit_code),
            reason=None if exit_code in (None, 0) else f"exit_{exit_code}",
            finished_at=entry.get("finished"),
            code=entry.get("code"),
            metadata={
                key: entry[key]
                for key in ("exit", "snapshots", "missing", "notes", "failed", "pid")
                if key in entry
            },
        )
    path.rename(path.with_name(path.name + ".imported"))
    return {"runs": len(entries), "affected": len(entries)}
