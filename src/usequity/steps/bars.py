"""Daily bars and official closes: which sessions to ask for, and how to write them."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta

import polars as pl
from equitylake_core.coverage import ATTEMPTS, attempted
from equitylake_core.lake import Lake, LakeWrite
from equitylake_core.source import Fetcher, FetchError

from usequity.datasets.daily_bars import closes
from usequity.datasets.daily_bars import coverage as bar_coverage
from usequity.datasets.daily_bars.source import fetch_day, fetch_range, recheck
from usequity.datasets.official_closes.source import fetch_session, listing_on
from usequity.health import SETTLE, Report, coverage, lost_periods
from usequity.roles import Assignment, sources_for
from usequity.sources import alpaca, massive

#: How far back an update looks for sessions without bars, unless told otherwise.
LOOKBACK = timedelta(days=10)


def _sessions_due(lake: Lake, since: date, now: datetime) -> list[date]:
    """Sessions from *since* on whose close is far enough behind *now* to be asked about."""
    calendar = lake.load("trading_calendar", start=since, end=now.date() + timedelta(days=1))
    return [
        row["trade_date"]
        for row in calendar.iter_rows(named=True)
        if row["close_at"] + SETTLE <= now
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
    resume: bool = False,
) -> None:
    """Fetch missing sessions and resume confirmed symbol gaps."""
    verify = massive.NAME in sources_for(roles, "daily_bars")
    pending = bar_coverage.pending(lake)
    # Automatic runs retain explicit debt without opening every historical hole.
    lower = min([start, *pending]) if resume else start
    plan = coverage(lake, now=moment, start=lower, datasets=("daily_bars",))
    if plan is None:
        return
    target = [date.fromisoformat(cell.period) for cell in plan.datasets["daily_bars"].gaps()]
    target = [day for day in target if day >= start or day in pending]
    if only is not None:
        target = [day for day in target if day in only]
    if not target:
        return
    excluded_closes = lost_periods(lake, "official_closes")
    pending = bar_coverage.pending(lake)
    stored = bar_coverage.symbols_by_day(
        Lake.load(
            lake,
            "daily_bars",
            start=min(target) - LOOKBACK,
            end=max(target),
            columns=["trade_date", "symbol"],
        )
    )
    for day in target:
        previous = pending.get(day)
        if previous == set() and not verify and stored.get(day):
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
        revised = None
        if have and previous is not None and found.reference is not None:
            revised = recheck(Lake.load(lake, "daily_bars", start=day, end=day), found.reference)
        with lake.write(f"daily-{day:%Y%m%d}") as write:
            if revised is not None and revised.height:
                if write.put("daily_bars", revised) != revised.height:
                    raise ValueError("Rejected provisional bar flag update")
            accepted = closes.put(write, lake, found.bars) if incoming else 0
            if found.expected is not None:
                verified = have | incoming if accepted == found.bars.height else have
                missing = (found.expected - verified) or None
            else:
                # A session with no rows is already a gap. Mark provisional rows explicitly.
                missing = set() if have or accepted else previous
            if found.expected is not None and accepted != found.bars.height:
                missing = (missing or set()) | (incoming - have)
            bar_coverage.record(write, day, previous, missing)
            if accepted and have and day.isoformat() not in excluded_closes:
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
    """Tickers ``security_attributes`` has an interval for somewhere in *start*..*end*."""
    rows = history.filter(
        (history["start_date"].is_null() | (history["start_date"] <= end))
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
    asking every ticker ``security_attributes`` knows. Asking a ticker on a day it
    was not in use returns nothing, so a ticker reused by a later security
    still yields the earlier holder's bars. With *uncovered*, sessions that
    already have bars are asked again, but only for the tickers no interval
    covers: that is what an earlier run, which asked only for tickers in use,
    left out. Either way a month is its own snapshot, so the run can stop and
    be repeated. A ticker the history does not know of is not fetched.
    """
    last = min(end or moment.date(), moment.date())
    excluded = {date.fromisoformat(d) for d in lost_periods(lake, "daily_bars")}
    excluded_closes = lost_periods(lake, "official_closes")
    due = [day for day in _sessions_due(lake, start, moment) if day <= last and day not in excluded]
    retries = set() if uncovered else set(due) & bar_coverage.pending(lake).keys()
    if retries:
        fetch_sessions(lake, fetcher, report, roles, start, moment, only=retries)
        due = [day for day in due if day not in retries]
    history = Lake.load(lake, "security_attributes")
    if history.is_empty():
        if due or not retries:
            report.notes.append("security identity is empty: run `useq sync --identity` first")
            report.missing.extend(due)
        return
    known = set(history["symbol"].unique().to_list())
    for first, final in _months(start, last):
        sessions = [day for day in due if first <= day <= final]
        if not sessions:
            continue
        have = set(
            Lake.load(lake, "daily_bars", start=first, end=final, columns=["trade_date"])[
                "trade_date"
            ].unique()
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
            # Cut the HTTP ranges themselves, including holes inside a month.
            cuts = [d for d in sorted(excluded) if target[0] < d < target[-1]]
            starts = [target[0], *(d + timedelta(days=1) for d in cuts)]
            ends = [*(d - timedelta(days=1) for d in cuts), target[-1]]
            bars = pl.concat(
                [
                    fetch_range(fetcher, symbols, days[0], days[-1])
                    for low, high in zip(starts, ends, strict=True)
                    if (days := [d for d in target if low <= d <= high])
                ]
            )
        except FetchError as exc:
            report.notes.append(f"{first:%Y-%m}: not fetched ({exc})")
            if uncovered:
                report.failures.append(f"daily bars: {report.notes[-1]}")
            else:
                report.missing.extend(target)
            progress(report.notes[-1])
            continue
        bars = bars.filter(pl.col("trade_date").is_in(target))
        if uncovered and not bars.is_empty():
            unassigned = [
                part.filter(pl.col("symbol").is_in(sorted(out_of_interval[day])))
                for (day,), part in bars.group_by("trade_date")
            ]
            existing = Lake.load(
                lake,
                "daily_bars",
                start=target[0],
                end=target[-1],
                columns=["trade_date", "symbol"],
            )
            bars = pl.concat(unassigned).join(existing, on=["trade_date", "symbol"], how="anti")
        got = set(bars["trade_date"].unique())
        if not uncovered:
            report.missing.extend(day for day in target if day not in got)
        if not bars.is_empty():
            with lake.write(f"backfill-{first:%Y%m}") as write:
                accepted = closes.put(write, lake, bars)
                if uncovered and accepted:
                    write.partial(
                        "official_closes",
                        [
                            day.isoformat()
                            for day in sorted(got)
                            if day.isoformat() not in excluded_closes
                        ],
                    )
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


# Separate entities keep retention evidence out of the session's coverage outcome.
_TRADES_KEPT = "trades:kept"
_TRADES_OMITTED = "trades:omitted"


def record_trades(write: LakeWrite, periods: list[str], *, archive: bool) -> None:
    entity = _TRADES_KEPT if archive else _TRADES_OMITTED
    write.complete("official_closes", [(period, entity) for period in periods])


def omitted_trades(lake: Lake, snapshot: int) -> set[str]:
    """Only explicit backfills at the checked snapshot may excuse absent trades."""
    with lake.catalog() as catalog:
        if not catalog.has_table(ATTEMPTS):
            return set()
        rows = catalog.records(ATTEMPTS, "dataset, period, entity, snapshot_id")
    return set(
        rows.filter(
            pl.col("dataset") == "official_closes",
            pl.col("entity").is_in([_TRADES_KEPT, _TRADES_OMITTED]),
            pl.col("snapshot_id") <= snapshot,
        )
        .sort("snapshot_id")
        .unique("period", keep="last")
        .filter(pl.col("entity") == _TRADES_OMITTED)["period"]
    )


def fetch_official_closes(
    lake: Lake,
    fetcher: Fetcher,
    report: Report,
    start: date,
    end: date | None = None,
    *,
    progress: Callable[[str], None] = lambda _line: None,
    archive: bool = False,
    resume: bool = False,
) -> int:
    """Official closes of every session from *start* that has bars and none yet; one snapshot a month.

    Returns the sessions fetched. A month is written as soon as its sessions are
    in, so a long backfill can stop and be run again. *archive* keeps the trades
    read (the daily sync does, for the replay check; a backfill does not).
    """
    with lake.catalog() as catalog:
        attempts = attempted(catalog, "official_closes")
    partial_days = attempts.filter(pl.col("outcome") == "partial")["period"]
    partial = {date.fromisoformat(period) for period in partial_days}
    recent = start
    if resume:
        start = min([start, *partial])
    calendar = Lake.load(lake, "trading_calendar", start=start, end=end)
    bars = Lake.load(lake, "daily_bars", start=start, end=end, columns=["trade_date", "symbol"])
    have = set(
        Lake.load(lake, "official_closes", start=start, end=end, columns=["trade_date"])[
            "trade_date"
        ]
        .unique()
        .to_list()
    )
    # A late bar can reopen a session previously answered with rows or no prints.
    with lake.catalog() as catalog:
        attempts = attempted(catalog, "official_closes")
    empty_days = attempts.filter(pl.col("outcome").is_in(["empty", "lost"]))["period"]
    partial_days = attempts.filter(pl.col("outcome") == "partial")["period"]
    have |= {date.fromisoformat(period) for period in empty_days}
    have -= partial
    owed = sorted(set(bars["trade_date"].unique().to_list()) - have, reverse=True)
    owed = [day for day in owed if day >= recent or day in partial]
    if not owed:
        return 0
    history = Lake.load(lake, "security_attributes")
    known = Lake.load(lake, "securities")
    close_at = dict(calendar.select("trade_date", "close_at").iter_rows())
    symbols_by_day = bar_coverage.symbols_by_day(bars)
    done = 0
    for month in sorted({day.replace(day=1) for day in owed}, reverse=True):
        frames: dict[date, pl.DataFrame] = {}
        empty: list[date] = []
        for day in [d for d in owed if d.replace(day=1) == month]:
            symbols = sorted(symbols_by_day[day])
            try:
                found = fetch_session(
                    fetcher,
                    day,
                    close_at[day],
                    symbols,
                    listing_on(history, known, day),
                    archive=archive,
                )
            except FetchError as exc:
                report.notes.append(f"{day}: official closes not fetched ({exc})")
                if day not in report.missing:
                    report.missing.append(day)
                continue
            if found.is_empty():
                empty.append(day)
            else:
                frames[day] = found
            done += 1
        if frames or empty:
            with lake.write(f"official-closes-{month:%Y%m}") as write:
                if frames:
                    batch = pl.concat(list(frames.values())).with_columns(
                        source=pl.lit(alpaca.NAME)
                    )
                    accepted = write.put("official_closes", batch)
                    closes.reprice(write, lake, batch)
                    if accepted == batch.height:
                        write.complete(
                            "official_closes", [day.isoformat() for day in frames if day in partial]
                        )
                    else:
                        write.partial("official_closes", [day.isoformat() for day in frames])
                        report.missing.extend(day for day in frames if day not in report.missing)
                if empty:
                    # Asked and no closing print: answered, not to be asked again.
                    write.empty("official_closes", [day.isoformat() for day in empty])
                record_trades(
                    write, [day.isoformat() for day in (*frames, *empty)], archive=archive
                )
                commit = write.commit(message=f"official_closes {month:%Y-%m}")
            if commit is not None:
                report.commits.append(commit)
            progress(
                f"official closes {month:%Y-%m}: {sum(f.height for f in frames.values()):,} rows, "
                f"{len(frames) + len(empty)} sessions"
            )
    return done
