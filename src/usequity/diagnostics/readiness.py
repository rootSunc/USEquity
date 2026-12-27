"""Measure first observed availability, keeping publication and probe clocks separate."""

from __future__ import annotations

import json
import sqlite3
from bisect import bisect_left
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from math import ceil
from pathlib import Path

from equitylake_core.arrivals import TABLE
from equitylake_core.coverage import ATTEMPTS
from equitylake_core.lake import Lake

from usequity.calendar import EASTERN, sessions
from usequity.diagnostics.probes import DATASETS, DAYS, GRACE, Observation
from usequity.health import RUNS
from usequity.schedule import DEFAULT_AT

LATE = timedelta(minutes=5)
MIN_SESSIONS = 16
DAY = timedelta(days=1)


@dataclass(frozen=True)
class Step:
    dataset: str
    run_start: datetime
    started: datetime
    snapshots: tuple[int, ...]
    wrote: bool
    backfill: bool


def _steps(root: Path) -> list[Step]:
    """The snapshot list joins a publication to its run without guessing from a time window."""
    path = root / RUNS
    if not path.is_file():
        return []
    query = """
        SELECT s.step, r.started_at, s.started_at, s.snapshots_json, s.rows, r.job
        FROM runs r JOIN run_steps s USING (run_id)
        WHERE s.step IN ('daily bars', 'official closes', 'short volume')
          AND s.started_at IS NOT NULL ORDER BY s.started_at
    """
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        return [
            Step(
                name.replace(" ", "_"),
                datetime.fromisoformat(run).astimezone(EASTERN),
                datetime.fromisoformat(at).astimezone(EASTERN),
                tuple(json.loads(snapshots)),
                rows > 0,
                job == "backfill",
            )
            for name, run, at, snapshots, rows, job in db.execute(query)
        ]


def _due(day: date) -> datetime:
    # The timer runs on weekends too.
    return datetime.combine(day + DAY, DEFAULT_AT, EASTERN)


def _kind(day: date, run: str, baseline: bool, at: datetime, step: Step | None) -> str:
    if baseline:
        return "baseline"
    due = _due(day)
    start = step.run_start if step else at.astimezone(EASTERN)
    batch = run.startswith("short-volume-") and run.removeprefix("short-volume-") < day.isoformat()
    if (
        batch
        or run.startswith("backfill-")
        or start.date() > due.date()
        or (step and step.backfill)
    ):
        return "backfill"
    if not step:
        return "unknown_start"
    if start > due + LATE:
        return "late_start"
    return "normal" if start >= due else "early_start"


def _stamp(at: datetime | None) -> str | None:
    return at.astimezone(EASTERN).isoformat() if at else None


def _summary(points: list[tuple[date, datetime]]) -> dict:
    """Nearest ranks on a local timeline starting at session midnight, across midnight."""
    offsets = sorted(
        at.astimezone(EASTERN).replace(tzinfo=None) - datetime.combine(day, time())
        for day, at in points
    )

    def rank(p: float) -> str | None:
        if not offsets:
            return None
        delta = offsets[ceil(p * len(offsets)) - 1]
        hour, rest = divmod(delta.seconds, 3600)
        return f"T+{delta.days} {hour:02}:{rest // 60:02}:{rest % 60:02}"

    days = [day.isoformat() for day, _ in points]
    return dict(
        n=len(days),
        first=min(days, default=None),
        last=max(days, default=None),
        p50=rank(0.5),
        p90=rank(0.9),
    )


def _independent(samples: list[Observation]) -> dict:
    """One upper bound per session, including left-censored successes."""
    by_day = defaultdict(list)
    for row in samples:
        by_day[row.day].append(row)
    windows, points, clocks = [], [], set()
    observed = set()
    for day, rows in sorted(by_day.items()):
        market = sessions(day, day)
        if not market:
            continue
        valid = [
            row
            for row in rows
            if row.finished is not None
            and market[0].close_at <= row.slot <= row.started < row.slot + GRACE
            and row.started <= row.finished < _due(day)
        ]
        first = min(
            (r for r in valid if r.outcome == "success"), key=lambda r: r.finished, default=None
        )
        empty = max(
            (
                r.started
                for r in valid
                if r.outcome == "empty" and (not first or r.finished < first.started)
            ),
            default=None,
        )
        if first:
            points.append((day, first.finished))
            slot = first.slot.astimezone(EASTERN)
            clocks.add((slot.date() - day, slot.hour, slot.minute))
            actual = first.started.astimezone(EASTERN)
            observed.add((actual.date() - day, actual.hour, actual.minute))
        windows.append(
            dict(
                day=day.isoformat(),
                last_empty=_stamp(empty),
                first_success=_stamp(first.finished if first else None),
            )
        )
    reasons = []
    if len(points) < MIN_SESSIONS:
        reasons.append("few_sessions")
    if not points or (points[-1][0] - points[0][0]).days < DAYS - 4:
        reasons.append("short_span")
    if min(len(clocks), len(observed)) <= 1:
        reasons.append("fixed_clock" if points else "no_success")
    bounded = sum(bool(w["last_empty"] and w["first_success"]) for w in windows)
    if not bounded:
        reasons.append("no_lower_bound")
    return {
        "first_success": _summary(points),
        "distinct_slots": len(clocks),
        "bounded": bounded,
        "outcomes": dict(Counter(r.outcome for r in samples)),
        "windows": windows,
        "hold_reasons": reasons,
    }


def _replay(steps: list[Step], trial: time) -> dict:
    """Stress the clock change: an earlier ask can still be empty.

    Keep manual and catch-up runs at their recorded times. For daily starts,
    carry the observed launch jitter and step offset to the trial clock.
    A historical success must retain a retry at its original time if the new
    ask is empty. Dropping that retry can delay the whole batch.
    """
    writes = [s for s in steps if s.wrote]
    shift = datetime.combine(date.min, trial) - datetime.combine(date.min, DEFAULT_AT)
    scheduled = set()
    for step in steps:
        due = datetime.combine(step.run_start.date(), DEFAULT_AT, EASTERN)
        if not step.backfill and due <= step.run_start <= due + LATE:
            scheduled.add(step)

    def move(step: Step) -> datetime:
        return step.started + shift if step in scheduled else step.started

    def delays(opportunities: list[datetime]) -> list[dict]:
        # In the conservative case a gap becomes fillable at the original ask.
        # Look for the next observed opportunity, including later catch-up runs.
        opportunities.sort()
        risks = []
        for step in writes:
            i = bisect_left(opportunities, step.started)
            retry = opportunities[i] if i < len(opportunities) else None
            if retry != step.started:
                risks.append(
                    dict(
                        original=_stamp(step.started),
                        trial=_stamp(move(step)),
                        next_opportunity=_stamp(retry),
                    )
                )
        return risks

    replacement = [move(s) for s in steps]
    retaining = replacement + [s.started for s in scheduled]
    return {
        "steps": len(steps),
        "nonempty_steps": len(writes),
        "first": _stamp(min((s.started for s in writes), default=None)),
        "last": _stamp(max((s.started for s in writes), default=None)),
        "scheduled_nonempty": sum(s in scheduled for s in writes),
        "replace_at_risk": delays(replacement),
        "retaining_original_at_risk": delays(retaining),
    }


def report(lake: Lake, probes: list[Observation], trial: time) -> dict:
    """Read the entire empty history, including attempts later superseded by a completion."""
    if trial.tzinfo or trial.second or trial.microsecond:
        raise ValueError("use a New York clock time HH:MM")
    with lake.catalog() as catalog:
        snapshot = catalog.snapshot()
        arrivals = (
            catalog.records(TABLE, "*, snapshot_id").to_dicts() if catalog.has_table(TABLE) else []
        )
        attempts = []
        if catalog.has_table(ATTEMPTS):
            rows = catalog.records(ATTEMPTS)
            attempts = rows.filter(rows["dataset"].is_in(DATASETS)).to_dicts()
    steps = _steps(lake.root)
    by_snapshot = {(s.dataset, snap): s for s in steps for snap in s.snapshots}
    negative = defaultdict(list)
    for row in attempts:
        if not row["entity"] and row.get("outcome") in (None, "empty"):
            negative[row["dataset"], row["period"]].append(row["asked_at"])
    result = {}
    for name in DATASETS:
        details, normal = [], []
        for row in sorted(arrivals, key=lambda a: a["period"]):
            if row["dataset"] != name:
                continue
            day = date.fromisoformat(row["period"])
            at = row["first_at"]
            step = by_snapshot.get((name, row["snapshot_id"]))
            kind = _kind(day, row["run"], row["baseline"], at, step)
            if kind == "normal":
                normal.append((day, at))
            market = sessions(day, day)
            earlier = negative.get((name, row["period"]), [])
            empty = max(
                (t for t in earlier if market and market[0].close_at <= t < at), default=None
            )
            details.append(
                dict(
                    day=row["period"],
                    kind=kind,
                    first_at=_stamp(at),
                    run_start=_stamp(step.run_start if step else None),
                    last_empty=_stamp(empty) if kind != "baseline" else None,
                )
            )
        replay = _replay([s for s in steps if s.dataset == name], trial)
        independent = _independent([p for p in probes if p.dataset == name])
        blockers = list(independent["hold_reasons"])
        if not replay["scheduled_nonempty"]:
            blockers.append("no_scheduled_history")
        if replay["replace_at_risk"]:
            blockers.append("retry_at_risk")
        result[name] = {
            "replacement_blockers": blockers,
            "arrivals": details,
            "counts": dict(Counter(d["kind"] for d in details)),
            "normal_publication": _summary(normal),
            "empty_attempts": sum(
                len(v) for (dataset, _), v in negative.items() if dataset == name
            ),
            "independent": independent,
            "replay": replay,
        }
    return {
        "snapshot": snapshot,
        "timezone": str(EASTERN),
        "keep": DEFAULT_AT.strftime("%H:%M"),
        "trial": trial.strftime("%H:%M"),
        "datasets": result,
    }
