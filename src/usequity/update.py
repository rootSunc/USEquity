"""Bringing the lake up to date: derive what is computed, fetch what is missing."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

from equitylake_core.lake import Commit, Lake
from equitylake_core.raw import RawArchive
from equitylake_core.source import Fetcher, FetchError

from usequity import config
from usequity import sec as sec_lake
from usequity.datasets import adj_factors, corporate_actions, daily_bars, securities
from usequity.market import DERIVED, ROLES, VENDORS
from usequity.roles import Assignment, lost, primary, resolve, sources_for
from usequity.sources import alpaca, massive

#: How far back an update looks for sessions without bars, unless told otherwise.
LOOKBACK = timedelta(days=10)
#: The consolidated tape may only be asked about what is at least 15 minutes old.
SETTLE = timedelta(minutes=30)
#: The full reference list is some forty paced requests; it is fetched this often.
IDENTITY_EVERY = timedelta(days=7)


@dataclass
class Report:
    """What an update did."""

    commits: list[Commit] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    #: Sessions that still have no bars after the update.
    missing: list[date] = field(default_factory=list)
    requests: dict[str, int] = field(default_factory=dict)


def fetcher_for(lake: Lake) -> Fetcher | None:
    """A fetcher for the sources this lake may ask, archiving under the lake; ``None`` if none."""
    policies = config.policies(lake.root)
    if not policies:
        return None
    return Fetcher(policies, archive=RawArchive(lake.root / "raw"))


def roles_for(fetcher: Fetcher | None) -> list[Assignment]:
    """Fill every role from the vendors *fetcher* may ask, as a lake with no settings would."""
    names = set(fetcher.policies) if fetcher is not None else set()
    return resolve(ROLES, {name: "" if name in names else "not configured" for name in VENDORS}, {})


def _identity_is_stale(lake: Lake, fetcher: Fetcher, moment: datetime) -> bool:
    """Whether the reference list was last fetched longer ago than ``IDENTITY_EVERY``."""
    if fetcher.archive is None:
        return True
    fetched = [
        datetime.fromisoformat(entry["fetched_at"])
        for entry in fetcher.archive.entries(massive.NAME)
        if entry["key"] == "tickers/true" and entry["status"] == 200
    ]
    return not fetched or moment - max(fetched) >= IDENTITY_EVERY


def _refresh_identity(
    lake: Lake, fetcher: Fetcher, moment: datetime, roles: list[Assignment]
) -> Commit | None:
    found, history = securities.fetch(
        fetcher,
        moment.date(),
        Lake.load(lake, "symbol_history"),
        renames=alpaca.NAME in sources_for(roles, "securities"),
    )
    with lake.write(f"identity-{moment:%Y%m%d}") as write:
        write.replace("securities", found)
        write.replace("symbol_history", history)
        return write.commit(message=f"identity {moment.date()}")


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
    identity: bool | None = None,
    actions: bool = False,
    fill_sec: bool | None = None,
    roles: list[Assignment] | None = None,
    progress: Callable[[str], None] = lambda _line: None,
) -> Report:
    """Derive the computed datasets, then fetch every finished session that has no bars.

    Each session is its own snapshot, so an update that stops half way keeps
    what it got; a session a source would not serve stays missing and is
    asked for again by the next update. Security identity is rebuilt when
    *identity* says so; left to itself, once a week.

    *roles* says which vendor fills which role for each dataset (see
    :func:`usequity.config.assignments`); left out, every vendor *fetcher* may
    ask is used. A dataset whose primary role is empty is not fetched, and
    every empty role is reported with what the lake goes without.
    """
    moment = now or datetime.now(UTC)
    report = Report()
    roles = roles if roles is not None else roles_for(fetcher)
    derived = _derive(lake, moment.date())
    if derived is not None:
        report.commits.append(derived)
    if fetcher is None:
        report.notes.append("no source is configured: only computed datasets were updated")
        return report
    report.notes.extend(lost(roles))
    if primary(roles, "securities") is not None and (
        identity or (identity is None and _identity_is_stale(lake, fetcher, moment))
    ):
        try:
            rebuilt = _refresh_identity(lake, fetcher, moment, roles)
        except FetchError as exc:
            report.notes.append(f"security identity not refreshed ({exc})")
        else:
            if rebuilt is not None:
                report.commits.append(rebuilt)
    if primary(roles, "daily_bars") is not None:
        _fetch_sessions(lake, fetcher, report, roles, since or moment.date() - LOOKBACK, moment)
    if actions and primary(roles, "corporate_actions") is not None:
        _refresh_actions(lake, fetcher, report, roles, progress)
    elif any("daily_bars" in commit.rows for commit in report.commits):
        _rederive_factors(lake, report)
    if primary(roles, "filings") is not None:
        _refresh_sec(lake, fetcher, report, roles, moment, fill_sec, progress)
    report.requests = dict(fetcher.requests)
    return report


def _refresh_sec(
    lake: Lake,
    fetcher: Fetcher,
    report: Report,
    roles: list[Assignment],
    moment: datetime,
    fill: bool | None,
    progress: Callable[[str], None],
) -> None:
    """Issuers, filings and facts: a fill from the bulk files when far behind, else day by day.

    *fill* forces a fill (``True``) or forbids one (``False``); left to
    itself, a fill runs when nothing is stored or the last filing is more than
    ``CATCH_UP`` old.
    """
    try:
        ciks = sec_lake.followed(lake, fetcher)
    except FetchError as exc:
        report.notes.append(f"sec: not refreshed ({exc})")
        return
    last = sec_lake.last_filed(lake)
    today = moment.date()
    behind = last is None or today - last > sec_lake.CATCH_UP
    if fill or (fill is None and behind):
        if primary(roles, "financial_facts") is None:
            report.notes.append("sec: a fill needs the financial_facts role too")
            return
        progress(f"sec: filling from the bulk files for {len(ciks):,} issuers (about 3 GB)")
        done = sec_lake.fill(lake, fetcher, ciks, progress=progress)
        last = sec_lake.last_filed(lake)
    elif last is None:
        report.notes.append("sec: nothing stored yet; run `usequity update --sec-fill`")
        return
    else:
        done = sec_lake.Report()
    if last is not None:
        days = sec_lake.days_to_refresh(last, today)
        more = sec_lake.refresh(lake, fetcher, ciks, days, progress=progress)
        done.commits.extend(more.commits)
        done.notes.extend(more.notes)
    report.commits.extend(done.commits)
    report.notes.extend(done.notes)


def _fetch_sessions(
    lake: Lake,
    fetcher: Fetcher,
    report: Report,
    roles: list[Assignment],
    start: date,
    moment: datetime,
) -> None:
    """Fetch every finished session from *start* that has no bars, one snapshot each."""
    verify = massive.NAME in sources_for(roles, "daily_bars")
    due = _sessions_due(lake, start, moment)
    stored = Lake.load(lake, "daily_bars", start=start, columns=["date", "symbol"])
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
            bars, notes = daily_bars.fetch_day(fetcher, day, known, verify=verify)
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


def _rederive_factors(lake: Lake, report: Report) -> None:
    """Recompute the adjustment factors once new sessions may have reached a stored ex-date."""
    actions = Lake.load(lake, "corporate_actions")
    if actions.is_empty():
        return
    bars = Lake.load(lake, "daily_bars", columns=["symbol", "date", "close"])
    factors = adj_factors.derive(actions, bars, Lake.load(lake, "symbol_history"))
    with lake.write(f"factors-{date.today():%Y%m%d}") as write:
        write.replace("adj_factors", factors)
        commit = write.commit(message="adj_factors")
    if commit is not None:
        report.commits.append(commit)


def _refresh_actions(
    lake: Lake,
    fetcher: Fetcher,
    report: Report,
    roles: list[Assignment],
    progress: Callable[[str], None],
) -> None:
    """Replace corporate actions and recompute the adjustment factors.

    The first run takes every split and dividends since 2016. A later run
    refetches the last two weeks and keeps the older rows, so a correction
    near the edge is picked up without rereading the whole history.
    """
    history = Lake.load(lake, "symbol_history")
    stored = Lake.load(lake, "corporate_actions")
    since = None
    if stored.height:
        since = stored["ex_date"].max() - corporate_actions.OVERLAP
    try:
        fresh = corporate_actions.fetch(
            fetcher,
            history,
            since=since,
            spin_offs=alpaca.NAME in sources_for(roles, "corporate_actions"),
            progress=progress,
        )
    except FetchError as exc:
        report.notes.append(f"corporate actions not refreshed ({exc})")
        return
    actions = fresh if since is None else corporate_actions.merge(stored, fresh, since)
    bars = Lake.load(lake, "daily_bars", columns=["symbol", "date", "close"])
    factors = adj_factors.derive(actions, bars, history)
    with lake.write(f"actions-{date.today():%Y%m%d}") as write:
        write.replace("corporate_actions", actions)
        write.replace("adj_factors", factors)
        commit = write.commit(message="corporate actions")
    if commit is not None:
        report.commits.append(commit)
    progress(f"corporate actions: {actions.height:,} events, {factors.height:,} factor rows")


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
    start: date,
    end: date | None = None,
    *,
    now: datetime | None = None,
    uncovered: bool = False,
    progress: Callable[[str], None] = lambda line: None,
) -> Report:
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
    moment = now or datetime.now(UTC)
    report = Report()
    last = min(end or moment.date(), moment.date())
    due = _sessions_due(lake, start, moment)
    history = Lake.load(lake, "symbol_history")
    if history.is_empty():
        report.notes.append("security identity is empty: run `usequity update --identity` first")
        report.missing = [day for day in due if day <= last]
        return report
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
        symbols = sorted(known - _covered(history, target[0], target[-1]) if uncovered else known)
        if not symbols:
            continue
        try:
            bars = daily_bars.fetch_range(fetcher, symbols, target[0], target[-1])
        except FetchError as exc:
            report.notes.append(f"{first:%Y-%m}: not fetched ({exc})")
            if not uncovered:
                report.missing.extend(target)
            progress(report.notes[-1])
            continue
        bars = bars.filter(bars["date"].is_in(target))
        got = set(bars["date"].unique())
        if not uncovered:
            report.missing.extend(day for day in target if day not in got)
        if not bars.is_empty():
            with lake.write(f"backfill-{first:%Y%m}") as write:
                write.put("daily_bars", bars)
                commit = write.commit(message=f"daily_bars {first:%Y-%m}")
            if commit is not None:
                report.commits.append(commit)
        progress(
            f"{first:%Y-%m}: {bars.height:,} rows for {len(got)} of {len(target)} session(s), "
            f"{bars['symbol'].n_unique():,} of {len(symbols):,} symbols asked; "
            f"{fetcher.requests.get(alpaca.NAME, 0):,} requests so far"
        )
    report.requests = dict(fetcher.requests)
    return report
