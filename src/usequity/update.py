"""Bringing the lake up to date: derive what is computed, fetch what is missing."""

from __future__ import annotations

import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

import polars as pl
from equitylake_core.lake import Commit, Lake
from equitylake_core.raw import RawArchive
from equitylake_core.source import Fetcher, FetchError

from usequity import config, retention
from usequity import sec as sec_lake
from usequity.datasets import (
    adj_factors,
    corporate_actions,
    daily_bars,
    official_closes,
    securities,
)
from usequity.health import due, final_session, refreshed_label, refreshed_on
from usequity.market import DERIVED, ROLES, VENDORS
from usequity.roles import Assignment, lost, primary, resolve, sources_for
from usequity.sources import alpaca, massive, openfigi, yahoo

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
    #: Steps that failed, each with its traceback; the other steps still ran.
    failures: list[str] = field(default_factory=list)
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


def _refresh_identity(
    lake: Lake,
    fetcher: Fetcher,
    moment: datetime,
    roles: list[Assignment],
    notes: list[str] | None = None,
    progress: Callable[[str], None] = lambda _line: None,
) -> Commit | None:
    found, history = securities.fetch(
        fetcher,
        moment.date(),
        Lake.load(lake, "symbol_history"),
        renames=alpaca.NAME in sources_for(roles, "securities"),
        traded=lambda symbols: securities.traded_in(lake, symbols),
        figis=openfigi.NAME in sources_for(roles, "securities"),
        known=Lake.load(lake, "securities"),
        progress=progress,
        notes=notes,
    )
    with lake.write(f"identity-{moment:%Y%m%d}") as write:
        write.replace("securities", found)
        write.replace("symbol_history", history)
        # Recorded even when nothing changed: the weekly rebuild was done.
        write.empty("securities", [refreshed_label(moment.date())])
        write.empty("symbol_history", [refreshed_label(moment.date())])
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
    actions: bool | None = None,
    fill_sec: bool | None = None,
    roles: list[Assignment] | None = None,
    progress: Callable[[str], None] = lambda _line: None,
) -> Report:
    """Derive the computed datasets, then fetch every finished session that has no bars.

    Each session is its own snapshot, so an update that stops half way keeps
    what it got; a session a source would not serve stays missing and is
    asked for again by the next update. Security identity (weekly) and
    corporate actions (daily) are refreshed when their coverage says one is
    due (:mod:`usequity.health`); *identity* and *actions* force (``True``)
    or skip (``False``) them.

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

    def identity_step() -> None:
        if primary(roles, "securities") is None:
            return
        if not (identity or (identity is None and due(lake, "securities", moment))):
            return
        try:
            rebuilt = _refresh_identity(lake, fetcher, moment, roles, report.notes, progress)
        except FetchError as exc:
            report.notes.append(f"security identity not refreshed ({exc})")
        else:
            if rebuilt is not None:
                report.commits.append(rebuilt)

    bars_from = actions_from = None

    def bars_step() -> None:
        nonlocal bars_from, actions_from
        bars_from = _settled_source(lake, "daily_bars", primary(roles, "daily_bars"), report)
        actions_from = _settled_source(
            lake, "corporate_actions", primary(roles, "corporate_actions"), report
        )
        if bars_from == yahoo.NAME:
            _fetch_watchlist(
                lake, fetcher, report, moment, actions=actions_from == yahoo.NAME, progress=progress
            )
        elif bars_from is not None:
            _fetch_sessions(lake, fetcher, report, roles, since or moment.date() - LOOKBACK, moment)

    def closes_step() -> None:
        if bars_from == alpaca.NAME and primary(roles, "official_closes") == alpaca.NAME:
            fetch_official_closes(
                lake, fetcher, report, since or moment.date() - LOOKBACK, progress=progress
            )

    def actions_step() -> None:
        wanted = actions if actions is not None else due(lake, "corporate_actions", moment)
        if wanted and actions_from == massive.NAME:
            _refresh_actions(lake, fetcher, report, roles, progress)
        elif any(set(commit.rows) & {"daily_bars", "official_closes"} for commit in report.commits):
            _rederive_factors(lake, report)

    def sec_step() -> None:
        if primary(roles, "filings") is not None:
            _refresh_sec(lake, fetcher, report, roles, moment, fill_sec, progress)

    # Each step stands alone: one that fails is reported and the others still run,
    # so a fault in one dataset does not leave every other one stale.
    for name, step in (
        ("security identity", identity_step),
        ("daily bars", bars_step),
        ("official closes", closes_step),
        ("corporate actions", actions_step),
        ("sec", sec_step),
    ):
        try:
            step()
        except Exception:  # noqa: BLE001 - reported with its traceback, never swallowed
            report.failures.append(f"{name}: failed\n{traceback.format_exc()}")
    report.requests = dict(fetcher.requests)
    if not report.failures:
        try:
            done = retention.apply(lake, now=moment)
        except Exception:  # noqa: BLE001 - reported with its traceback
            report.failures.append(f"retention: failed\n{traceback.format_exc()}")
        else:
            if done.expired or done.files_deleted or done.orphans_deleted:
                report.notes.append(
                    f"retention: {done.expired} snapshot(s) expired, "
                    f"{done.files_deleted + done.orphans_deleted} file(s) deleted"
                )
            elif done.skipped:
                report.notes.append(f"retention: skipped ({done.skipped})")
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
        scope = config.sec_scope(lake.root)
        ciks = sec_lake.followed(
            lake, fetcher, config.watchlist(lake.root) if scope == "watchlist" else None
        )
    except FetchError as exc:
        report.notes.append(f"sec: not refreshed ({exc})")
        return
    last = sec_lake.last_indexed(lake)
    today = moment.date()
    behind = last is None or today - last > sec_lake.CATCH_UP
    if fill or (fill is None and behind):
        if primary(roles, "financial_facts") is None:
            report.notes.append("sec: a fill needs the financial_facts role too")
            return
        if len(ciks) <= sec_lake.BY_ISSUER:
            done = sec_lake.fill_issuers(lake, fetcher, ciks, now=moment, progress=progress)
        else:
            progress(f"sec: filling from the bulk files for {len(ciks):,} issuers (about 3 GB)")
            done = sec_lake.fill(lake, fetcher, ciks, progress=progress)
        last = sec_lake.last_indexed(lake)
    else:
        done = sec_lake.Report()
    if last is not None:
        days = sec_lake.days_to_refresh(last, today)
        more = sec_lake.refresh(lake, fetcher, ciks, days, now=moment, progress=progress)
        done.commits.extend(more.commits)
        done.notes.extend(more.notes)
    report.commits.extend(done.commits)
    report.notes.extend(done.notes)


def stored_sources(lake: Lake, dataset: str) -> set[str]:
    """The vendors the stored rows of *dataset* came from, judged by its latest partition."""
    spec = lake.registry[dataset]
    last = next((item.last for item in lake.summary() if item.dataset == dataset), None)
    if last is None:
        return set()
    start = None
    if spec.partition != "none" and spec.time is not None:
        start = spec.period(spec.label(date.fromisoformat(str(last)[:10])))[0]
    rows = Lake.load(lake, dataset, start=start, columns=["source"])
    return set(rows["source"].drop_nulls().unique().to_list())


def _settled_source(lake: Lake, dataset: str, chosen: str | None, report: Report) -> str | None:
    """*chosen*, unless the stored rows came from another vendor: one table, one source.

    Moving a table to another vendor (a key added, a key gone) is a deliberate
    replacement, ``usequity backfill --replace``, never a quiet mix.
    """
    if chosen is None:
        return None
    stored = stored_sources(lake, dataset)
    if not stored or stored == {chosen}:
        return chosen
    report.notes.append(
        f"{dataset}: its rows come from {', '.join(sorted(stored))} and this lake now takes them "
        f"from {chosen}; not mixed. Run `usequity backfill --start 2016-01-01 --replace` to "
        "replace them, or turn the new source off in lake.toml"
    )
    return None


def _fetch_watchlist(
    lake: Lake,
    fetcher: Fetcher,
    report: Report,
    moment: datetime,
    *,
    actions: bool,
    start: date | None = None,
    progress: Callable[[str], None] = lambda _line: None,
) -> None:
    """Bars (and, with *actions*, splits and dividends) of the watchlist's tickers from Yahoo.

    Each ticker is asked from a little before its last stored session, or
    from *start* (2016) when nothing is stored or its rows still rest on a
    spin-off Yahoo may not have applied yet. One snapshot for the lot.
    """
    symbols = config.watchlist(lake.root)
    final = final_session(lake, moment)
    if not symbols:
        report.notes.append(
            "daily_bars: Yahoo fills only a watchlist; list tickers under [watchlist] symbols "
            "in lake.toml"
        )
        return
    if final is None:
        return
    floor = start or date(2016, 1, 1)
    stored = Lake.load(
        lake,
        "daily_bars",
        where=pl.col("symbol").is_in(symbols),
        columns=["symbol", "date", "flags"],
    )
    last = dict(stored.group_by("symbol").agg(pl.col("date").max()).iter_rows())
    redo = set(
        stored.filter(pl.col("flags").list.contains(yahoo.GUESSED))["symbol"].unique().to_list()
    )
    asks = {
        symbol: (
            floor
            if start is not None or symbol not in last or symbol in redo
            else max(floor, last[symbol] - timedelta(days=10))
        )
        for symbol in symbols
    }
    if all(begin > final for begin in asks.values()):
        return
    answers = fetcher.fetch_all(
        [yahoo.chart_request(symbol, begin, final) for symbol, begin in asks.items()]
    )
    bars, events = [], []
    for (symbol, begin), answer in zip(asks.items(), answers, strict=True):
        if isinstance(answer, FetchError):
            reason = (
                "not on Yahoo (delisted, or not its ticker)" if answer.status == 404 else answer
            )
            report.notes.append(f"{symbol}: {reason}")
            continue
        found, happened = yahoo.parse_chart(answer, symbol)
        bars.append(found.filter(pl.col("date").is_between(begin, final)))
        if actions and happened.height:
            events.append(happened.filter(pl.col("ex_date") >= begin))
    rows = pl.concat(bars) if bars else pl.DataFrame()
    with lake.write(f"watchlist-{moment:%Y%m%d}") as write:
        if rows.height:
            write.put("daily_bars", rows.with_columns(source=pl.lit(yahoo.NAME)))
        if actions:
            if events:
                happened = pl.concat(events, how="diagonal").with_columns(source=pl.lit(yahoo.NAME))
                write.put("corporate_actions", corporate_actions.number(happened))
            write.empty("corporate_actions", [refreshed_label(moment.date())])
        commit = write.commit(message=f"watchlist {moment.date()}")
    if commit is not None:
        report.commits.append(commit)
        if "daily_bars" in commit.rows or "corporate_actions" in commit.rows:
            _rederive_factors(lake, report)
    progress(f"watchlist: {len(symbols)} tickers, {rows.height:,} bars")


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


def closes(lake: Lake) -> pl.DataFrame:
    """Every stored session's close for pricing dividends: the official close where known.

    ``symbol``, ``date``, ``close``. Alpaca's own close is the last sale, which for
    a thinly traded name, or a fund before mid-2022, is not the official close.
    """
    bars = Lake.load(lake, "daily_bars", columns=["symbol", "date", "close"])
    official = Lake.load(lake, "official_closes", columns=["symbol", "date", "price"])
    if official.is_empty():
        return bars
    return (
        bars.join(official, on=["symbol", "date"], how="left")
        .with_columns(close=pl.coalesce("price", "close"))
        .drop("price")
    )


def fetch_official_closes(
    lake: Lake,
    fetcher: Fetcher,
    report: Report,
    start: date,
    end: date | None = None,
    *,
    progress: Callable[[str], None] = lambda _line: None,
) -> int:
    """Official closes of every session from *start* that has bars and none yet; one snapshot a month.

    Returns the sessions fetched. A month is written as soon as its sessions are
    in, so a long backfill can stop and be run again.
    """
    calendar = Lake.load(lake, "trading_calendar", start=start, end=end)
    bars = Lake.load(lake, "daily_bars", start=start, end=end, columns=["date", "symbol"])
    have = set(
        Lake.load(lake, "official_closes", start=start, end=end, columns=["date"])["date"]
        .unique()
        .to_list()
    )
    # A session asked for and found without closing prints is answered too.
    with lake.catalog() as catalog:
        from equitylake_core import coverage as cov

        asked = cov.attempted(catalog, "official_closes")["period"].to_list()
    have |= {date.fromisoformat(period) for period in asked}
    owed = sorted(set(bars["date"].unique().to_list()) - have, reverse=True)
    if not owed:
        return 0
    history = Lake.load(lake, "symbol_history")
    known = Lake.load(lake, "securities")
    close_at = dict(calendar.select("date", "close_at").iter_rows())
    done = 0
    for month in sorted({day.replace(day=1) for day in owed}, reverse=True):
        frames = []
        empty: list[date] = []
        for day in [d for d in owed if d.replace(day=1) == month]:
            symbols = bars.filter(pl.col("date") == day)["symbol"].to_list()
            try:
                found = official_closes.fetch_session(
                    fetcher,
                    day,
                    close_at[day],
                    symbols,
                    official_closes.listing_on(history, known, day),
                )
            except FetchError as exc:
                report.notes.append(f"{day}: official closes not fetched ({exc})")
                continue
            if found.is_empty():
                empty.append(day)
            else:
                frames.append(found)
            done += 1
        if frames or empty:
            with lake.write(f"official-closes-{month:%Y%m}") as write:
                if frames:
                    write.put(
                        "official_closes",
                        pl.concat(frames).with_columns(source=pl.lit(alpaca.NAME)),
                    )
                if empty:
                    # Asked and no closing print: answered, not to be asked again.
                    write.empty("official_closes", [day.isoformat() for day in empty])
                commit = write.commit(message=f"official_closes {month:%Y-%m}")
            if commit is not None:
                report.commits.append(commit)
            progress(
                f"official closes {month:%Y-%m}: {sum(f.height for f in frames):,} rows, "
                f"{len(frames) + len(empty)} sessions"
            )
    return done


def _rederive_factors(lake: Lake, report: Report) -> None:
    """Recompute the adjustment factors once new sessions may have reached a stored ex-date."""
    actions = Lake.load(lake, "corporate_actions")
    if actions.is_empty():
        return
    bars = closes(lake)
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
    asks again from two weeks before the last refresh, future ex-dates
    included, and keeps the older rows, so a correction near the edge is
    picked up without rereading the whole history. The window starts at the
    last refresh, not at the latest stored ex-date: dividends are declared
    years ahead (one for 2030 was stored), and counting from them asked for
    nothing new.
    """
    history = Lake.load(lake, "symbol_history")
    stored = Lake.load(lake, "corporate_actions")
    since = None
    last = refreshed_on(lake, "corporate_actions")
    if stored.height and last is not None:
        since = min(last, date.today()) - corporate_actions.OVERLAP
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
    bars = closes(lake)
    factors = adj_factors.derive(actions, bars, history)
    with lake.write(f"actions-{date.today():%Y%m%d}") as write:
        write.replace("corporate_actions", actions)
        write.empty("corporate_actions", [refreshed_label(date.today())])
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


def replace_sources(
    lake: Lake,
    fetcher: Fetcher,
    roles: list[Assignment],
    start: date,
    *,
    now: datetime | None = None,
    progress: Callable[[str], None] = lambda _line: None,
) -> Report:
    """Move bars and corporate actions to the vendors this lake now takes them from.

    Each table whose stored rows came from another vendor is emptied (its
    adjustment factors too) and filled again: from Yahoo for the watchlist,
    or from Alpaca a month at a time from *start*. Corporate actions from
    Massive come back with the next ``update``.
    """
    moment = now or datetime.now(UTC)
    report = Report()
    bars_from = primary(roles, "daily_bars")
    actions_from = primary(roles, "corporate_actions")
    cleared = []
    for dataset, chosen in (("daily_bars", bars_from), ("corporate_actions", actions_from)):
        stored = stored_sources(lake, dataset)
        if chosen is not None and stored and stored != {chosen}:
            cleared.append(dataset)
    if not cleared:
        report.notes.append("nothing to replace: every table already comes from its source")
        return report
    with lake.write(f"replace-{moment:%Y%m%d}") as write:
        for dataset in cleared:
            write.replace(dataset, Lake.load(lake, dataset).head(0))
        if "corporate_actions" in cleared:
            write.replace("adj_factors", Lake.load(lake, "adj_factors").head(0))
        commit = write.commit(message=f"cleared {', '.join(cleared)} to change source")
    if commit is not None:
        report.commits.append(commit)
    progress(f"cleared {', '.join(cleared)}")
    if bars_from == yahoo.NAME:
        _fetch_watchlist(
            lake,
            fetcher,
            report,
            moment,
            actions=actions_from == yahoo.NAME,
            start=start,
            progress=progress,
        )
    elif "daily_bars" in cleared:
        filled = backfill(lake, fetcher, start, now=moment, progress=progress)
        report.commits.extend(filled.commits)
        report.notes.extend(filled.notes)
        report.missing = filled.missing
    return report
