"""Daily publication from one checked regular-session snapshot.

Only the tables a closing read needs decide the verdict. A failed fetch or
check of any other table does not hold the session back.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from importlib.util import find_spec
from pathlib import Path

import polars as pl

from usequity.calendar import EASTERN, sessions
from usequity.config import RELEASE_FILE
from usequity.health import SETTLE, coverage
from usequity.market import REGISTRY
from usequity.query.lake import open_lake
from usequity.steps.derivations import DERIVATIONS, pending

#: Core 0.5 has the release format. On 0.4 a lake works as before, without a release.
AVAILABLE = find_spec("equitylake_core.release") is not None
if AVAILABLE:
    from equitylake_core.release import build_release, publish_release, stable_lake_id

__all__ = ["AVAILABLE", "RELEASE_FILE", "blocking", "data_versions", "session_release"]

_DAILY = ("daily_bars", "returns", "market_breadth", "valuation_metrics")
_REQUIRED = (*_DAILY, "adj_factors", "securities", "security_attributes", "trading_calendar")


def data_versions() -> dict[str, str]:
    """The rule version of each derived table, as this install computes it.

    Compare it with ``data_versions`` in a lake's ``meta/latest_release.json``: a
    higher version there means the lake was written by newer rules than these.
    """
    return {name: f"v{derived.version}" for name, derived in DERIVATIONS.items()}


def blocking(findings: Iterable[dict]) -> tuple[str, ...]:
    """The failures of a whole-lake check that concern the closing tables.

    Those are a failure of a required table, and one of the invariants between
    tables. A check named after a table it reads (``replay short_volume``,
    ``filing_events inputs``) counts only when that table is required.
    """
    names = set(REGISTRY.names())
    issues = []
    for item in findings:
        if item["severity"] != "error":
            continue
        about = ({item["dataset"]} | set(item["check"].split())) & names
        if not about or about & set(_REQUIRED):
            issues.append(f"{item['check']}: {item['message']}")
    return tuple(issues)


def session_release(
    root: str | Path,
    *,
    now: datetime | None = None,
    publish: bool = False,
    issues: tuple[str, ...] = (),
    checked_snapshot: int | None = None,
) -> dict:
    """Check the latest settled session; with *publish*, return the release that stands after it."""
    if not AVAILABLE:
        raise RuntimeError("a session release needs equitylake-core 0.5 or later")
    moment = now or datetime.now(UTC)
    if moment.utcoffset() is None:
        raise ValueError("the session cutoff needs a time zone")
    today = moment.astimezone(EASTERN).date()
    settled = max(
        (s for s in sessions(today - timedelta(days=30), today) if s.close_at + SETTLE <= moment),
        key=lambda s: s.day,
    )
    latest = settled.day
    lake = open_lake(root)
    version = lake.snapshot()
    if checked_snapshot is not None and version != checked_snapshot:
        raise ValueError("snapshot changed after the whole-lake check")
    problems = list(issues)
    tables = (*_DAILY, "trading_calendar")
    frames = lake.load_session(tables, day=latest, snapshot=version)
    for name in tables:
        if frames[name].is_empty():
            problems.append(f"{name}: no rows for {latest}")
    calendar = frames["trading_calendar"]
    if calendar.height != 1 or calendar["close_at"].item() != settled.close_at:
        problems.append("trading_calendar: wrong regular close")
    breadth = frames["market_breadth"]
    if (
        breadth.height != 1
        or not breadth.filter(
            (pl.col("total_count") > 0) & pl.col("advance_ratio").is_between(0.0, 1.0)
        ).height
    ):
        problems.append("market_breadth: invalid closing breadth")
    bars = frames["daily_bars"]
    if not {"SPY", "QQQ"} <= set(
        bars.filter((pl.col("close") > 0) & pl.col("close").is_finite())["symbol"]
    ):
        problems.append("daily_bars: missing benchmark close")
    plan = coverage(lake, now=moment, start=latest, datasets=("daily_bars",))
    if plan is not None and (owed := plan.counts()["daily_bars"]["gap"]):
        problems.append(f"daily_bars: {owed} cell(s) of the session still owed")
    if set(bars["symbol"]) != set(frames["returns"]["symbol"]):
        problems.append("returns: incomplete symbol coverage")
    # Factors are events, not daily observations. Check their build and inputs
    # instead of requiring a split or dividend on every session.
    problems.extend(
        f"pending derivation: {name}"
        for name in pending(lake, snapshot=version)
        if name in _REQUIRED
    )
    payload = build_release(
        lake,
        lake_id=stable_lake_id(lake.root / "lake.json", lake.root, prefix="us"),
        market="us",
        session=latest,
        snapshot=version,
        required=_REQUIRED,
        data_versions={name: v for name, v in data_versions().items() if name in _REQUIRED},
        issues=problems,
        now=moment,
    )
    if publish:
        return publish_release(lake, lake.root / RELEASE_FILE, payload)
    return payload
