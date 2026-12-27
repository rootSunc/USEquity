"""Read-only evidence for the first scheduled sync that can cover a new session."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

from equitylake_core.app.jobs import ACTIVE, Jobs, shown_state
from equitylake_core.app.journal import Journal
from equitylake_core.lake import Lake
from equitylake_core.plan import Plan

from usequity import calendar, health, schedule
from usequity.calendar import EASTERN
from usequity.datasets import corporate_actions
from usequity.datasets.daily_bars import coverage as bars

SESSION_TABLES = ("daily_bars", "official_closes", "short_volume")
COMMANDS = {"sync", "repair", "upgrade", "clean", "mark-lost", "sec", "update", "backfill"}
RECORD_ERRORS = (
    sqlite3.Error,
    OSError,
    TypeError,
    ValueError,
    KeyError,
    IndexError,
    AttributeError,
    OverflowError,
)


def local(timestamp: str) -> datetime:
    moment = datetime.fromisoformat(timestamp)
    if moment.tzinfo is None:
        raise ValueError("expected a timestamp with a time zone")
    return moment.astimezone(EASTERN)


def timer(root: Path) -> dict:
    try:
        timer = schedule.installed(root)
        if timer is None:
            return {"state": "not_installed" if schedule.timer(root).available() else "unknown"}
        seen = timer.observe()
        if seen.get("error"):
            return {"state": "unknown"}
        active = seen.get("active") and seen.get("owned")
        at = schedule.scheduled_at(timer)
        return {
            "state": "active" if active else "inactive",
            "at": time.fromisoformat(at).strftime("%H:%M") if at else None,
        }
    except (OSError, ValueError, schedule.ScheduleError):
        return {"state": "unknown"}


def claims(root: Path, today: date) -> dict:
    """A claim records an attempt, never its success. Ignore yesterday's pending retry."""
    try:
        data = json.loads((root / schedule.CLAIMS).read_bytes())
        key = today.isoformat()
        waiting = data.get("waiting", {})
        result = {}
        if data.get("update") == key:
            result["attempt"] = int(data.get("attempt", 1))
            if data.get("retry_at"):
                retry = local(data["retry_at"])
                if retry.date() == today:
                    result["retry_at"] = retry
        if waiting.get("day") == key:
            result["waiting"] = "sleep" if waiting.get("lid") else "dns"
            result["since"] = local(waiting["since"])
        return result
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return {"unreadable": True}


class _ReadOnly:
    """Core's regular connections can create or migrate tables, even on a list call."""

    path: Path

    @contextmanager
    def _connect(self):
        uri = self.path.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=1)) as db:
            db.row_factory = sqlite3.Row
            yield db

    def has_table(self, table: str) -> bool:
        if not self.path.is_file():
            return False
        with self._connect() as db:
            return bool(db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (table,)).fetchone())


class ReadOnlyJournal(_ReadOnly, Journal):
    def runs(self, last=5, job=None):
        return super().runs(last, job) if self.has_table("runs") else []

    def steps(self, run_id):
        return super().steps(run_id) if self.has_table("run_steps") else []


class _Queue(_ReadOnly, Jobs):
    pass


def lock_dir(root: Path) -> Path:
    return Path(root) / "locks"


def queue(root: Path, today: date) -> dict:
    queue = _Queue(root / health.RUNS)
    active, attempts = [], []
    if queue.has_table("jobs"):
        midnight = datetime.combine(today, time.min, EASTERN).astimezone(UTC)
        recent = queue.list(since=midnight.isoformat(), limit=None)
        older = [
            j for j in queue.list(states=ACTIVE, limit=None) if local(j.created_at).date() < today
        ]
        for job in recent + older:
            state = shown_state(job, lock_dir(root))
            args = job.payload.get("argv") or []
            scheduled = job.requested_by == "schedule" and args == ["sync"]
            # Do not expose argv, working directories, launchers, output paths or environment.
            item = {
                "command": args[0] if args and args[0] in COMMANDS else "command",
                "state": state.value,
                "scheduled": scheduled,
                "created": local(job.created_at),
            }
            if state in ACTIVE:
                active.append(item)
            if scheduled and item["created"].date() == today:
                attempts.append(
                    {
                        **item,
                        "started": local(job.started_at) if job.started_at else None,
                        "finished": local(job.finished_at) if job.finished_at else None,
                        "exit": (job.outcome or {}).get("exit_code", job.exit_code),
                    }
                )
    return {"active": active, "attempts": attempts}


def record(run: dict) -> dict:
    return {
        "id": run["run_id"],
        "started": local(run["started_at"]),
        "finished": local(run["finished_at"]) if run["finished_at"] else None,
        "state": run["status"],
        "exit": run["metadata"].get("exit"),
        "missing": len(run["metadata"].get("missing") or []),
        "failed": len(run["metadata"].get("failed") or []),
    }


def settled_session(now: datetime) -> calendar.Session:
    """Use the exchange calendar, even when the lake's copy is empty or out of date."""
    moment = now.astimezone(EASTERN)
    today = moment.date()
    recent = calendar.sessions(today - timedelta(days=30), today)
    return next(s for s in reversed(recent) if s.close_at + health.SETTLE <= moment)


def mark_check(queue: dict, origin_run: str | None) -> None:
    """The scheduled worker keeps its slot while checking the completed sync."""
    if origin_run:
        for job in queue["active"]:
            if job["scheduled"] and job["state"] == "running":
                job["command"] = "check"


def awaiting_sync(
    available: datetime,
    now: datetime,
    timer: dict,
    claims: dict,
    queue: dict | None,
    runs: list[dict] | None,
) -> bool:
    """Only delay alerts during the first eligible daily sync window."""
    if timer["state"] != "active" or not timer.get("at"):
        return False
    if queue is None or runs is None or claims.get("unreadable"):
        return False
    previous = datetime.combine(
        now.astimezone(EASTERN).date() - timedelta(days=1), time.fromisoformat(timer["at"]), EASTERN
    )
    if available <= previous:
        return False
    if claims.get("waiting") or claims.get("retry_at"):
        return True
    if any(job["command"] in ("sync", "update") for job in queue["active"]):
        return True
    if any(run["state"] == "running" for run in runs):
        return True
    # A morning sync predates the next close, even if it finishes after that close.
    completed = any(
        run["started"] >= available and (run["finished"] or run["state"] == "interrupted")
        for run in runs
    ) or any(
        (job["started"] or job["created"]) >= available and job["state"] not in ACTIVE
        for job in queue["attempts"]
    )
    return not completed


def _awaiting_session(root: Path, session: calendar.Session, now: datetime) -> bool:
    daily = timer(root)
    if daily["state"] != "active":
        return False
    today = now.astimezone(EASTERN).date()
    journal = ReadOnlyJournal(root / health.RUNS, lock_root=root)
    try:
        jobs = queue(root, today)
        runs = [record(r) for r in journal.runs(last=5, job="update")]
        checks = journal.runs(last=1, job="check")
        if checks and checks[0]["status"] == "running":
            mark_check(jobs, checks[0]["metadata"].get("origin_run"))
        return awaiting_sync(
            session.close_at + health.SETTLE, now, daily, claims(root, today), jobs, runs
        )
    except RECORD_ERRORS:
        return False


def pending_periods(lake: Lake, plan: Plan, gaps: dict[str, int], now: datetime) -> dict[str, str]:
    """The exact cells to report as information. Leave the planner's counts intact."""
    if not gaps.keys() & {*SESSION_TABLES, "corporate_actions"}:
        return {}
    session = settled_session(now)
    if session.day != plan.scope.end or not _awaiting_session(lake.root, session, now):
        return {}
    pending = {}
    for name in SESSION_TABLES:
        if name not in gaps:
            continue
        cells = plan.datasets[name].cells
        period = str(session.day)
        if cells.filter(period=period, state="gap").height:
            pending[name] = period
    if "daily_bars" in pending and session.day in bars.pending(lake):
        del pending["daily_bars"]
    # A by-write plan keeps only the newest due period. Require evidence that
    # the previous session's refresh was covered before deferring the new one.
    if "corporate_actions" in gaps:
        lag = corporate_actions.SPEC.coverage.lag
        previous = settled_session(session.close_at).day - lag
        last = health.refreshed_on(lake, "corporate_actions")
        period = str(session.day - lag)
        cells = plan.datasets["corporate_actions"].cells
        if last and last >= previous and cells.filter(period=period, state="gap").height:
            pending["corporate_actions"] = period
    return pending
