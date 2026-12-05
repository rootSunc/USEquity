"""Fetch missing regular sessions and backfill historical Alpaca bars."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta

import polars as pl
from equitylake_core.lake import Lake
from equitylake_core.source import Fetcher, FetchError

from usequity.datasets.daily_bars import coverage as bar_coverage
from usequity.datasets.daily_bars.source import fetch_day, fetch_range
from usequity.health import SETTLE, Report, coverage
from usequity.roles import Assignment, sources_for
from usequity.sources import alpaca, massive

#: How far back an update looks for sessions without bars, unless told otherwise.
LOOKBACK = timedelta(days=10)


def _sessions_due(lake: Lake, since: date, now: datetime) -> list[date]:
    """Sessions from *since* on whose close is far enough behind *now* to be asked about."""
    calendar = lake.load("trading_calendar", start=since, end=now.date() + timedelta(days=1))
    return [
        row["date"] for row in calendar.iter_rows(named=True) if row["close_at"] + SETTLE <= now
    ]


def fetch_sessions(
    lake: Lake,
    fetcher: Fetcher,
    report: Report,
    roles: list[Assignment],
    start: date,
    moment: datetime,
    *,
    only: set[date] | None = None,
) -> None:
    """Fetch missing sessions and resume confirmed symbol gaps."""
    verify = massive.NAME in sources_for(roles, "daily_bars")
    plan = coverage(lake, now=moment, start=start, datasets=("daily_bars",))
    if plan is None:
        return
    target = [date.fromisoformat(cell.period) for cell in plan.datasets["daily_bars"].gaps()]
    if only is not None:
        target = [day for day in target if day in only]
    if not target:
        return
    pending = bar_coverage.pending(lake)
    stored = bar_coverage.symbols_by_day(
        Lake.load(
            lake,
            "daily_bars",
            start=min(target) - LOOKBACK,
            end=max(target),
            columns=["date", "symbol"],
        )
    )
    for day in target:
        previous = pending.get(day)
        if previous == set() and not verify:
            report.notes.append(f"{day}: cannot verify the session without Massive")
            report.missing.append(day)
            continue
        have = stored.get(day, set())
        earlier = max((seen for seen in stored if seen < day), default=None)
        found = fetch_day(
            fetcher,
            day,
            sorted(stored.get(earlier, set())),
            stored=have,
            verify=verify,
            retry=previous or None,
        )
        report.notes.extend(found.notes)
        incoming = set(found.bars["symbol"])
        with lake.write(f"daily-{day:%Y%m%d}") as write:
            accepted = write.put("daily_bars", found.bars) if incoming else 0
            if found.expected is not None:
                verified = have | incoming if accepted == found.bars.height else have
                missing = (found.expected - verified) or None
            else:
                missing = set() if verify and (have or accepted) else previous
            if accepted != found.bars.height:
                missing = (missing or set()) | (incoming - have)
            bar_coverage.record(write, day, previous, missing)
            if accepted and have:
                write.partial("official_closes", [day.isoformat()])
            commit = write.commit(message=f"daily_bars {day}")
        if commit is not None:
            report.commits.append(commit)
        if missing is not None or not (have or accepted):
            report.missing.append(day)
            if missing:
                report.notes.append(f"{day}: Alpaca still owes {len(missing):,} symbol(s)")
        if incoming and accepted == found.bars.height:
            stored[day] = have | incoming


def _months(start: date, end: date) -> list[tuple[date, date]]:
    """The calendar months from *start* to *end*, each cut to that range, latest first."""
    found = []
    first = start
    while first <= end:
        following = date(first.year + (first.month == 12), first.month % 12 + 1, 1)
        found.append((first, min(end, following - timedelta(days=1))))
        first = following
    return found[::-1]


def _covered(history, start: date, end: date) -> set[str]:
    """Tickers ``symbol_history`` has an interval for somewhere in *start*..*end*."""
    rows = history.filter(
        (history["start_date"] <= end)
        & (history["end_date"].is_null() | (history["end_date"] >= start))
    )
    return set(rows["symbol"].unique().to_list())


def backfill(
    lake: Lake,
    fetcher: Fetcher,
    report: Report,
    roles: list[Assignment],
    start: date,
    end: date | None,
    *,
    moment: datetime,
    uncovered: bool,
    progress: Callable[[str], None],
) -> None:
    """Fetch bars from *start* to *end*, a month at a time, latest first.

    Without *uncovered*, every finished session that has no bars is fetched,
    asking every ticker ``symbol_history`` knows. Asking a ticker on a day it
    was not in use returns nothing, so a ticker reused by a later security
    still yields the earlier holder's bars. With *uncovered*, sessions that
    already have bars are asked again, but only for the tickers no interval
    covers: that is what an earlier run, which asked only for tickers in use,
    left out. Either way a month is its own snapshot, so the run can stop and
    be repeated. A ticker the history does not know of is not fetched.
    """
    last = min(end or moment.date(), moment.date())
    due = [day for day in _sessions_due(lake, start, moment) if day <= last]
    retries = set() if uncovered else set(due) & bar_coverage.pending(lake).keys()
    if retries:
        fetch_sessions(lake, fetcher, report, roles, start, moment, only=retries)
        due = [day for day in due if day not in retries]
    history = Lake.load(lake, "symbol_history")
    if history.is_empty():
        if due or not retries:
            report.notes.append(
                "security identity is empty: run `usequity update --identity` first"
            )
            report.missing.extend(due)
        return
    known = set(history["symbol"].unique().to_list())
    for first, final in _months(start, last):
        sessions = [day for day in due if first <= day <= final]
        if not sessions:
            continue
        have = set(
            Lake.load(lake, "daily_bars", start=first, end=final, columns=["date"])["date"].unique()
        )
        target = [day for day in sessions if (day in have) is uncovered]
        if not target:
            continue
        out_of_interval = (
            {day: known - _covered(history, day, day) for day in target} if uncovered else {}
        )
        symbols = sorted(set().union(*out_of_interval.values()) if uncovered else known)
        if not symbols:
            continue
        try:
            bars = fetch_range(fetcher, symbols, target[0], target[-1])
        except FetchError as exc:
            report.notes.append(f"{first:%Y-%m}: not fetched ({exc})")
            if uncovered:
                report.failures.append(f"daily bars: {report.notes[-1]}")
            else:
                report.missing.extend(target)
            progress(report.notes[-1])
            continue
        bars = bars.filter(pl.col("date").is_in(target))
        if uncovered and not bars.is_empty():
            unassigned = [
                part.filter(pl.col("symbol").is_in(sorted(out_of_interval[day])))
                for (day,), part in bars.group_by("date")
            ]
            existing = Lake.load(
                lake, "daily_bars", start=target[0], end=target[-1], columns=["date", "symbol"]
            )
            bars = pl.concat(unassigned).join(existing, on=["date", "symbol"], how="anti")
        got = set(bars["date"].unique())
        if not uncovered:
            report.missing.extend(day for day in target if day not in got)
        if not bars.is_empty():
            with lake.write(f"backfill-{first:%Y%m}") as write:
                accepted = write.put("daily_bars", bars)
                if uncovered and accepted:
                    write.partial("official_closes", [day.isoformat() for day in sorted(got)])
                if accepted != bars.height:
                    for day, symbols in bar_coverage.symbols_by_day(bars).items():
                        bar_coverage.record(write, day, None, symbols)
                        report.missing.append(day)
                commit = write.commit(message=f"daily_bars {first:%Y-%m}")
            if commit is not None:
                report.commits.append(commit)
        progress(
            f"{first:%Y-%m}: {bars.height:,} rows for {len(got)} of {len(target)} session(s), "
            f"{bars['symbol'].n_unique():,} of {len(symbols):,} symbols asked; "
            f"{fetcher.requests.get(alpaca.NAME, 0):,} requests so far"
        )
