"""Daily publication from one checked regular-session snapshot."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from importlib.util import find_spec
from pathlib import Path

import polars as pl
from equitylake_core.lake import Lake

from usequity.calendar import EASTERN, sessions
from usequity.health import SETTLE
from usequity.query.lake import open_lake
from usequity.steps.derivations import pending

if find_spec("equitylake_core.release") is None:
    from usequity.query._manifest import build_release, publish_release
else:
    from equitylake_core.release import build_release, publish_release

__all__ = ["session_release"]

_DAILY = ("daily_bars", "returns", "market_breadth", "valuation_metrics")
_REQUIRED = (*_DAILY, "adj_factors", "securities", "security_attributes", "trading_calendar")


def session_release(
    root: str | Path,
    *,
    now: datetime | None = None,
    publish: bool = False,
    issues: tuple[str, ...] = (),
    checked_snapshot: int | None = None,
) -> dict:
    """Check the latest settled session and optionally publish its native snapshot."""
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
    # Older compatible engines have only the single-table reader.
    tables = (*_DAILY, "trading_calendar")
    if hasattr(lake, "load_session"):
        frames = lake.load_session(tables, day=latest, snapshot=version)
    else:
        frames = {
            name: Lake.load(lake, name, start=latest, end=latest, snapshot=version, sort=False)
            for name in tables
        }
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
        root=lake.root,
        market="us",
        session=latest,
        snapshot=version,
        required=_REQUIRED,
        issues=problems,
        now=moment,
    )
    if publish:
        publish_release(lake, lake.root, payload)
    return payload
