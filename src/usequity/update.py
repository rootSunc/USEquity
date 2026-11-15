"""Bringing the lake up to date: derive what is computed, fetch what is missing."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

from equitylake_core.lake import Commit, Lake
from equitylake_core.raw import RawArchive
from equitylake_core.source import Fetcher, FetchError

from usequity import config
from usequity.datasets import daily_bars
from usequity.market import DERIVED
from usequity.sources import alpaca

#: How far back an update looks for sessions without bars, unless told otherwise.
LOOKBACK = timedelta(days=10)
#: The consolidated tape may only be asked about what is at least 15 minutes old.
SETTLE = timedelta(minutes=30)


@dataclass
class Report:
    """What an update did."""

    commits: list[Commit] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    #: Sessions that still have no bars after the update.
    missing: list[date] = field(default_factory=list)
    requests: dict[str, int] = field(default_factory=dict)


def fetcher_for(lake: Lake) -> Fetcher | None:
    """A fetcher for the configured sources that archives under the lake; ``None`` without Alpaca."""
    policies = config.policies()
    if alpaca.NAME not in policies:
        return None
    return Fetcher(policies, archive=RawArchive(lake.root / "raw"))


def _derive(lake: Lake, day: date) -> Commit | None:
    with lake.write(f"derive-{day:%Y%m%d}") as write:
        for dataset, derive in DERIVED.items():
            write.replace(dataset, derive(day))
        return write.commit(message=f"derive {day}")


def _sessions_due(lake: Lake, since: date, now: datetime) -> list[date]:
    """Sessions from *since* on whose close is far enough behind *now* to be asked about."""
    calendar = lake.load("trading_calendar", start=since, end=now.date() + timedelta(days=1))
    return [
        row["date"] for row in calendar.iter_rows(named=True) if row["close_at"] + SETTLE <= now
    ]


def update(
    lake: Lake,
    *,
    now: datetime | None = None,
    since: date | None = None,
    fetcher: Fetcher | None = None,
) -> Report:
    """Derive the computed datasets, then fetch every finished session that has no bars.

    Each session is its own snapshot, so an update that stops half way keeps
    what it got; a session a source would not serve stays missing and is
    asked for again by the next update.
    """
    moment = now or datetime.now(UTC)
    report = Report()
    derived = _derive(lake, moment.date())
    if derived is not None:
        report.commits.append(derived)
    if fetcher is None:
        report.notes.append("no source is configured: only computed datasets were updated")
        return report
    start = since or moment.date() - LOOKBACK
    due = _sessions_due(lake, start, moment)
    stored = lake.load("daily_bars", start=start, columns=["date", "symbol"])
    have = set(stored["date"].unique().to_list())
    known = (
        stored.filter(stored["date"] == stored["date"].max())["symbol"].to_list()
        if stored.height
        else []
    )
    for day in due:
        if day in have:
            continue
        try:
            bars, notes = daily_bars.fetch_day(fetcher, day, known)
        except FetchError as exc:
            report.notes.append(f"{day}: not fetched ({exc})")
            report.missing.append(day)
            continue
        report.notes.extend(notes)
        if bars.is_empty():
            report.missing.append(day)
            continue
        with lake.write(f"daily-{day:%Y%m%d}") as write:
            write.put("daily_bars", bars)
            commit = write.commit(message=f"daily_bars {day}")
        if commit is not None:
            report.commits.append(commit)
        known = bars["symbol"].to_list()
    report.requests = dict(fetcher.requests)
    return report
