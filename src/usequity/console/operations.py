"""Local operational evidence for the US console. Never start a job or probe a vendor."""

from __future__ import annotations

import json
import math
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

from equitylake_core.app.journal import Journal
from equitylake_core.lake import Lake

from usequity import access, calendar, health
from usequity.calendar import EASTERN
from usequity.datasets.daily_bars import coverage as bars
from usequity.diagnostics import verify
from usequity.monitor.service import DIRECTORY, EXIT
from usequity.roles import primary
from usequity.schedule import sync_window
from usequity.schedule.sync_window import RECORD_ERRORS, SESSION_TABLES, local, record
from usequity.steps import sec
from usequity.symbols import plain

ConsoleJournal = sync_window.ReadOnlyJournal


def _step_name(name: str) -> str:
    # Repair journals can name a derivation after its table.
    name = name.removeprefix("derive ").replace("_", " ")
    return "adjustment factors" if name == "adj factors" else name


def _repair_record(journal: Journal, repair: dict, affected: set[str]) -> dict:
    item = record(repair)
    meta = repair["metadata"]
    dates = meta.get("sessions") or []
    if day := meta.get("date") or meta.get("session"):
        dates = [day]
    steps = journal.steps(item["id"])
    successful = {_step_name(s["step"]) for s in steps if s["status"] == "success"}
    snapshots = {n for step in steps for n in step["snapshots"] if isinstance(n, int)}
    item.update(
        dates=sorted({date.fromisoformat(d).isoformat() for d in dates}),
        steps=sorted(affected & successful),
        base=meta.get("base", meta.get("before")),
        snapshot=max(snapshots, default=meta.get("after")),
        complete=bool(
            item["finished"]
            and item["finished"] >= item["started"]
            and item["state"] == "success"
            and item["exit"] in (None, 0)
            and not item["failed"]
            and not item["missing"]
            and all(s["status"] in ("success", "skipped") for s in steps)
        ),
    )
    return item


def _recovered(
    run: dict,
    affected: set[str],
    missing: set[str],
    covered: dict[str, set[str]],
    indexed: date | None,
) -> bool:
    """Reconcile the original incident, independently of today's target session."""
    if run["state"] not in ("failed", "degraded") or not (affected or missing):
        return False
    done = [repair for repair in run["repairs"] if repair["complete"]]
    if not done or not affected.issubset(step for r in done for step in r["steps"]):
        return False
    if not missing.issubset(day for r in done for day in r["dates"]):
        return False
    for table in SESSION_TABLES:
        step = _step_name(table)
        if step not in affected and affected:
            continue
        days = {d for r in done if not affected or step in r["steps"] for d in r["dates"]}
        if not days or not missing.issubset(days) or not days.issubset(covered.get(table, set())):
            return False
    if "sec" in affected:
        expected = run["started"].astimezone(UTC).date() - timedelta(days=1)
        if indexed is None or indexed < expected:
            return False
    return True


def _runs(
    journal: Journal, *, covered: dict[str, set[str]] | None = None, indexed: date | None = None
) -> list[dict]:
    updates = journal.runs(last=5, job="update")
    if not updates:
        return []
    # Repairs have their own history. They must never displace a sync in the last five.
    repairs = journal.runs(last=1000, job="repair")
    result = []
    for update in reversed(updates):
        item = record(update)
        item.update(repairs=[], repaired=False)
        result.append(item)
        linked = [r for r in repairs if r["metadata"].get("origin_run") == item["id"]]
        if not linked or not item["finished"]:
            continue
        meta = update["metadata"]
        affected = {_step_name(name) for name in meta.get("failed") or []}
        affected.update(
            _step_name(s["step"])
            for s in journal.steps(item["id"])
            if s["status"] in ("failed", "degraded", "interrupted")
        )
        for repair in linked:
            try:
                if local(repair["started_at"]) >= item["finished"]:
                    item["repairs"].append(_repair_record(journal, repair, affected))
            except RECORD_ERRORS:
                # An invalid repair must not hide the original failure.
                continue
        item["repaired"] = _recovered(
            item, affected, set(meta.get("missing") or []), covered or {}, indexed
        )
    return result


def _match_attempts(queue: dict, runs: list[dict], checking: str | None = None) -> None:
    """Link the sync separately from the worker which can outlive it during a check."""
    for job in queue["attempts"]:
        if not job["started"]:
            continue
        # Core timestamps runs to seconds, but jobs to microseconds.
        started = job["started"].replace(microsecond=0)
        candidates = [
            run for run in runs if run["finished"] and started <= run["started"] <= run["finished"]
        ]
        if job["state"] == "done" and job["finished"]:
            matches = [
                run
                for run in candidates
                if run["exit"] == job["exit"] and run["finished"] <= job["finished"]
            ]
        elif job["state"] == "running" and checking:
            matches = [run for run in candidates if run["id"] == checking]
        else:
            continue
        if len(matches) == 1:
            run = matches[0]
            job["sync_id"] = run["id"]
            if run["repaired"]:
                job["repaired"] = True


def _check(root: Path, current: int | None, journal: Journal | None = None) -> dict:
    result = _saved_check(root, current)
    if journal is not None:
        try:
            latest = journal.runs(last=1, job="check")
            if latest:
                attempt = record(latest[0])
                if attempt["state"] == "running":
                    result["state"] = "running"
                    result["origin_run"] = latest[0]["metadata"].get("origin_run")
                elif attempt["state"] == "interrupted" and (
                    "at" not in result or result["at"] < attempt["started"]
                ):
                    result["state"] = "interrupted"
        except RECORD_ERRORS:
            pass  # The saved report is useful even if the run table is unavailable.
    return result


def _saved_check(root: Path, current: int | None) -> dict:
    try:
        body = verify.saved(root)
        if body is None:
            return {"state": "unreadable" if (root / verify.REPORT).exists() else "missing"}
        checked = body["snapshot"]
        at = local(body["at"])
        gap = verify.freshness(checked, current)["snapshot_gap"]
        checks = [verify.as_check(item) for item in body["findings"]]
        states = [item.state for item in checks]
        pending = {
            name: date.fromisoformat(day)
            for item in checks
            if item.name == "coverage"
            for name, day in item.pending_sync.items()
            if name in (*SESSION_TABLES, "corporate_actions")
        }
        return {
            "state": "current" if gap == 0 else "stale",
            "snapshot": checked,
            "gap": gap,
            "at": at,
            "failures": states.count("fail"),
            "warnings": states.count("warn"),
            "pending_sync": pending,
            "reviews": _close_reviews(body),
        }
    except (ValueError, KeyError, AttributeError, TypeError, OverflowError):
        return {"state": "unreadable"}


def _monitor(root: Path) -> dict:
    """The latest attempt may be for an older session. Never send the raw report."""
    try:
        report = json.loads((root / DIRECTORY / "latest.json").read_bytes())
        if report["status"] not in EXIT:
            raise ValueError("unknown monitor status")
        return {
            "state": report["status"],
            "day": date.fromisoformat(report["day"]),
            "finished": local(report["finished"]),
        }
    except FileNotFoundError:
        return {"state": "missing"}
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        return {"state": "unreadable"}


def _symbol(value: str) -> str:
    if not plain(value):
        raise ValueError("invalid monitor symbol")
    return value


def _numbers(row: dict, *keys: str) -> dict:
    values = {key: row[key] for key in keys}
    if not all(type(v) in (float, int) and math.isfinite(v) for v in values.values()):
        raise ValueError("invalid monitor value")
    return values


def _close_reviews(report: dict) -> list[dict]:
    """Expose the verdict and evidence from the checked snapshot, never the raw archive."""
    result = []
    for session in report.get("replay", []):
        if session.get("dataset") != "official_closes":
            continue
        for item in session.get("reviews", []):
            if item["decision"] != "keep_last_sale" or item["date"] != session["date"]:
                raise ValueError("invalid close review")
            changes = {"daily", "published", "listing", "marker", "prints", "reference"}
            if not set(item["changed"]) <= changes:
                raise ValueError("unknown review change")
            result.append(
                {
                    "date": date.fromisoformat(item["date"]),
                    "symbol": _symbol(item["symbol"]),
                    "decision": item["decision"],
                    "state": "changed" if item["changed"] else "verified",
                    "changed": item["changed"],
                    **{
                        k: local(item[k])
                        for k in ("reviewed_at", "marker_at", "odd_lot_at", "last_sale_at")
                    },
                    **{k: _symbol(item[k]) for k in ("venue", "last_sale_venue", "listing")},
                    **_numbers(
                        item,
                        "snapshot",
                        "last",
                        "reference",
                        "marker",
                        "minutes",
                        "quantity",
                        "last_sale_size",
                    ),
                    **_numbers(
                        item,
                        *(
                            k
                            for k in ("current_close", "current_marker")
                            if item.get(k) is not None
                        ),
                    ),
                }
            )
    return result


def monitor_details(root: Path) -> dict:
    """Only serve selected fields of the finished alert matching the latest attempt."""
    latest = _monitor(root)
    if latest["state"] != "alert":
        return latest
    day = latest["day"].isoformat()
    try:
        report = json.loads((root / DIRECTORY / f"{day}.json").read_bytes())
        if (
            report["day"] != day
            or report["status"] != "alert"
            or local(report["finished"]) != latest["finished"]
        ):
            return {"state": "changed"}
        prices, volume = report["prices"], report["volume"]
        fields = []
        for item in prices["fields"]:
            if item["field"] not in ("open", "high", "low", "last"):
                raise ValueError("unknown price field")
            minute = item.get("first_reference_minute")
            fields.append(
                {
                    "symbol": _symbol(item["symbol"]),
                    "field": item["field"],
                    **_numbers(item, "primary", "reference", "delta"),
                    "minute": time.fromisoformat(minute).strftime("%H:%M") if minute else None,
                }
            )
        differences = [
            {
                "symbol": _symbol(item["symbol"]),
                **_numbers(item, "bar_trades", "bar_volume", "trade_delta", "volume_delta"),
            }
            for item in volume["differences"]
        ]
        issues = []
        for group, key in (
            (prices, "missing_flags"),
            (prices, "stale_flags"),
            (volume, "eligible_without_bar"),
            (volume, "ohlc_mismatch"),
        ):
            items = group.get(key, [])
            if not isinstance(items, list):
                raise ValueError("invalid monitor issue list")
            issues.extend({"symbol": _symbol(s), "kind": key} for s in items)
        if not (fields or differences or issues):
            raise ValueError("empty alert")
        return {
            **latest,
            **_numbers(report, "snapshot"),
            "prices": fields,
            "volume": differences,
            "issues": issues,
            "price_compared": _numbers(prices, "compared")["compared"],
            "volume_compared": _numbers(volume, "compared")["compared"]
            if volume["applicable"]
            else None,
        }
    except FileNotFoundError:
        return {"state": "missing"}
    except RECORD_ERRORS:
        return {"state": "unreadable"}


def _readiness(lake: Lake, now: datetime, target: date) -> tuple[dict, dict[str, set[str]]]:
    plan = health.coverage(lake, now=now, datasets=SESSION_TABLES)
    pending = bars.pending(lake)
    try:
        roles = access.assignments(lake.root)
    except (OSError, ValueError):
        roles = None
    tables = {}
    covered = {}
    for name in SESSION_TABLES:
        cells = (
            {}
            if plan is None
            else dict(plan.datasets[name].cells.select("period", "state").iter_rows())
        )
        state = cells.get(str(target), "unknown")
        covered[name] = {day for day, value in cells.items() if value == "covered"}
        if name in ("daily_bars", "official_closes"):
            covered[name].difference_update(map(str, pending))
        if target in pending:
            if name == "daily_bars":
                state = "partial" if pending[target] else "unverified"
            elif name == "official_closes" and state == "covered":
                state = "blocked"
        tables[name] = {
            "state": state,
            "source": primary(roles, name) if roles is not None else None,
            "older_gaps": sum(s == "gap" and day < str(target) for day, s in cells.items()),
            "lost": sum(s == "lost" for s in cells.values()),
        }
    facts = roles is not None and primary(roles, "financial_facts") is not None
    through = sec.last_indexed(lake, include_facts=facts)
    # SEC sync advances by dissemination day (UTC), including non-trading days.
    expected = now.astimezone(UTC).date() - timedelta(days=1)
    tables["filings"] = {
        "state": "unknown" if not through else "covered" if through >= expected else "gap",
        "source": primary(roles, "filings") if roles is not None else None,
        "through": through,
        "expected": expected,
        "includes_facts": facts,
    }
    readiness = {
        "calendar_through": plan.scope.end if plan else None,
        "tables": tables,
        "sources_known": roles is not None,
        "missing_symbols": len(pending.get(target, ())),
    }
    return readiness, covered


def target_session(now: datetime) -> date:
    return sync_window.settled_session(now).day


def _mark_pending(
    tables: dict,
    session: calendar.Session,
    now: datetime,
    timer: dict,
    claims: dict,
    queue: dict | None,
    runs: list[dict] | None,
) -> None:
    """Keep factual coverage intact. Only defer alerts for the first eligible daily sync."""
    for name, table in tables.items():
        if table["state"] != "gap" or not table["source"]:
            continue
        if name == "filings":
            # The index becomes due at UTC midnight. An older backlog is already overdue.
            if table["through"] != table["expected"] - timedelta(days=1):
                continue
            available = datetime.combine(table["expected"] + timedelta(days=1), time.min, UTC)
        else:
            available = session.close_at + health.SETTLE
        if sync_window.awaiting_sync(available, now, timer, claims, queue, runs):
            table["pending_sync"] = True


def status(lake: Lake, journal: Journal, *, now: datetime | None = None) -> dict:
    moment = (now or datetime.now(UTC)).astimezone(EASTERN)
    today = moment.date()
    session = sync_window.settled_session(moment)
    target = session.day
    root = lake.root
    before = lake.snapshot()
    readiness, covered = _readiness(lake, moment, target)
    try:
        queue = sync_window.queue(root, today)
    except RECORD_ERRORS:
        queue = None
    try:
        runs = _runs(journal, covered=covered, indexed=readiness["tables"]["filings"]["through"])
    except RECORD_ERRORS:
        runs = None
    timer = sync_window.timer(root)
    claims = sync_window.claims(root, today)
    current = lake.snapshot()
    check = _check(root, current, journal)
    if queue and runs:
        _match_attempts(queue, runs, check.get("origin_run"))
    if queue:
        sync_window.mark_check(queue, check.get("origin_run"))
    _mark_pending(readiness["tables"], session, moment, timer, claims, queue, runs)
    return {
        "now": moment,
        "target": target,
        "snapshot": current,
        "changed": before != current,
        "timer": timer,
        "claims": claims,
        "queue": queue,
        "runs": runs,
        "readiness": readiness,
        "check": check,
        "monitor": _monitor(root),
    }
