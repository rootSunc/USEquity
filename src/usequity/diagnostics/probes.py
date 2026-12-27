"""Bounded, opt-in readiness probes. No lake writes, raw archive or planner state."""

from __future__ import annotations

import json
import math
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

import polars as pl
from equitylake_core.source import Fetcher, Request, gather

from usequity import access, config
from usequity.calendar import EASTERN, Session, sessions
from usequity.datasets.daily_bars import alpaca as bars
from usequity.datasets.official_closes import alpaca as trades
from usequity.datasets.official_closes.source import WINDOW, select
from usequity.datasets.short_volume import finra

DATASETS = ("daily_bars", "official_closes", "short_volume")
DAYS = 28
GRACE = timedelta(minutes=10)
SYMBOL = "SPY"


@dataclass(frozen=True)
class Observation:
    dataset: str
    day: date
    slot: datetime
    started: datetime
    finished: datetime | None
    outcome: str


def slots(start: date) -> Iterator[tuple[Session, datetime]]:
    """28 calendar days of sessions. Rotate the first ask relative to the real close."""
    for index, session in enumerate(sessions(start, start + timedelta(days=DAYS - 1))):
        tomorrow = session.day + timedelta(days=1)
        for minutes in (35 + 30 * (index % 3), 150):
            yield session, (session.close_at + timedelta(minutes=minutes)).astimezone(EASTERN)
        yield session, datetime.combine(session.day, time(21), EASTERN)
        yield session, datetime.combine(tomorrow, time(3), EASTERN)
        yield session, datetime.combine(tomorrow, time(5, 45), EASTERN)


@dataclass(frozen=True)
class _Probe:
    dataset: str
    session: Session
    now: datetime

    def plan(self, gaps: pl.DataFrame) -> list[Request]:
        day, close = self.session.day, self.session.close_at
        if self.dataset == "short_volume":
            return [finra.day_request(day, "CNMS")]
        if self.dataset == "daily_bars":
            request = next(bars.bars_requests([SYMBOL], day, day, now=self.now))
        else:
            request = next(trades.trades_requests([SYMBOL], close, close + WINDOW))
        return [replace(request, archive=False, cells=((day.isoformat(), SYMBOL),))]

    def parse(self, request: Request, body: bytes) -> pl.DataFrame:
        return pl.DataFrame({"outcome": [_classify(self.dataset, self.session, body)]})


def _classify(dataset: str, session: Session, body: bytes) -> str:
    """A single page. A refusal, truncated page or wrong session gives no bound."""
    day, close = session.day, session.close_at
    if dataset == "short_volume":
        if not body.startswith(b"Date|Symbol|ShortVolume|"):
            return "invalid"
        rows = finra.parse_short_volume(body)
        trailer = body.strip().splitlines()[-1].strip()
        if not trailer.isdigit() or int(trailer) != rows.height:
            return "invalid"
        if rows.is_empty():
            return "empty"
        return "success" if (rows["trade_date"] == day).all() else "invalid"

    key = "bars" if dataset == "daily_bars" else "trades"
    page = json.loads(body)
    if not isinstance(page, dict) or key not in page or page.get("next_page_token"):
        return "invalid"
    if page[key] in (None, {}, {SYMBOL: []}):
        return "empty"
    if not isinstance(page[key], dict) or set(page[key]) != {SYMBOL}:
        return "invalid"
    if dataset == "daily_bars":
        frame = bars.parse_bars(body)
        if frame.height != 1 or frame["trade_date"][0] != day:
            return "invalid"
        price = frame["close"][0]
    else:
        prints = trades.parse_closing_prints(body)
        if prints.is_empty():
            return "no_print"
        if not prints["at"].is_between(close, close + WINDOW).all():
            return "invalid"
        selected = select(prints, {SYMBOL: "ARCX"}, day)
        if selected.is_empty():
            return "no_print"
        price = selected["price"][0]
    return "success" if price and math.isfinite(price) and price > 0 else "invalid"


def _fetcher(root: Path) -> Fetcher:
    policies = {
        name: replace(policy, attempts=1, timeout=20)
        for name, policy in access.policies(root).items()
        if name in ("alpaca", "finra")
    }
    return Fetcher(policies, pacing=config.pacing_path())


_SCHEMA = """CREATE TABLE IF NOT EXISTS probes (
    dataset TEXT, day TEXT, slot TEXT, started TEXT, finished TEXT, outcome TEXT,
    PRIMARY KEY (dataset, day, slot)
)"""


def observations(path: Path) -> list[Observation]:
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            rows = db.execute(
                "SELECT dataset, day, slot, started, finished, outcome FROM probes ORDER BY started"
            ).fetchall()
    except sqlite3.Error as exc:
        raise ValueError(f"cannot read probe journal {path}: {exc}") from exc
    return [
        Observation(
            name,
            date.fromisoformat(day),
            datetime.fromisoformat(slot),
            datetime.fromisoformat(started),
            datetime.fromisoformat(finished) if finished else None,
            outcome,
        )
        for name, day, slot, started, finished, outcome in rows
    ]


def _now() -> datetime:
    return datetime.now(UTC)


def tick(root: Path, path: Path, start: date, *, clock: Callable[[], datetime] = _now) -> dict:
    """Claim a due slot before asking. A missed slot is never filled retrospectively."""
    if path.resolve().is_relative_to(root.resolve()):
        raise ValueError("use a probe journal outside the lake")
    now = clock()
    due = next(((s, t) for s, t in slots(start) if t <= now < t + GRACE), None)
    if due is None:
        return {}
    session, slot = due
    fetcher = _fetcher(root)
    result = {}
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if tables - {"probes"}:
            raise ValueError("use a dedicated probe journal")
        db.execute(_SCHEMA)
        for name in DATASETS:
            asked = clock()
            if not slot <= asked < slot + GRACE:
                break
            key = name, session.day.isoformat(), slot.isoformat()
            with db:
                claim = db.execute(
                    "INSERT OR IGNORE INTO probes SELECT ?, ?, ?, ?, NULL, 'started' "
                    "WHERE NOT EXISTS (SELECT 1 FROM probes "
                    "WHERE dataset=? AND day=? AND outcome='success')",
                    (*key, asked.isoformat(), *key[:2]),
                )
            if not claim.rowcount:
                continue
            try:
                source = "finra" if name == "short_volume" else "alpaca"
                outcome = "disabled"
                if source in fetcher.policies:
                    answer = gather(fetcher, _Probe(name, session, asked), pl.DataFrame())
                    if answer.failed:
                        status = answer.failed[0].status
                        outcome = f"http_{status}" if status else "network_error"
                    else:
                        outcome = answer.rows.item()
            except (
                ValueError,
                KeyError,
                TypeError,
                AttributeError,
                OverflowError,
                pl.exceptions.PolarsError,
            ):
                outcome = "invalid"
            with db:
                db.execute(
                    "UPDATE probes SET finished=?, outcome=? WHERE dataset=? AND day=? AND slot=?",
                    (clock().isoformat(), outcome, *key),
                )
            result[name] = outcome
    return result
