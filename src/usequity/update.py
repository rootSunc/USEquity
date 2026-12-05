"""Bringing the lake up to date: derive what is computed, fetch what is missing."""

from __future__ import annotations

import traceback
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

import polars as pl
from equitylake_core.coverage import attempted
from equitylake_core.lake import Commit, Lake
from equitylake_core.lock import lake_lock
from equitylake_core.raw import RawArchive
from equitylake_core.source import Fetcher, FetchError

from usequity import access, config, retention
from usequity import sec as sec_lake
from usequity.datasets import (
    adj_factors,
    corporate_actions,
    securities,
)
from usequity.datasets.daily_bars import coverage as bar_coverage
from usequity.datasets.daily_bars import refresh as bar_refresh
from usequity.datasets.daily_bars.yahoo import GUESSED, chart_request, parse_chart
from usequity.datasets.official_closes.refresh import closes, closing_prices, fetch_official_closes
from usequity.health import Report, due, final_session, refreshed_label, refreshed_on
from usequity.market import DERIVED, ROLES, VENDORS
from usequity.roles import Assignment, lost, primary, resolve, sources_for
from usequity.sources import alpaca, massive, openfigi, yahoo

_FACTOR_INPUTS = {"corporate_actions", "daily_bars", "official_closes", "symbol_history"}
_FACTORS_COMPUTED = "computed"


def fetcher_for(lake: Lake) -> Fetcher | None:
    """A fetcher for the sources this lake may ask, archiving under the lake; ``None`` if none."""
    policies = access.policies(lake.root)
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
    :func:`usequity.access.assignments`); left out, every vendor *fetcher* may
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
        _rederive_factors(lake, report)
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
            report.failures.append(f"security identity: not refreshed ({exc})")
        else:
            if rebuilt is not None:
                report.commits.append(rebuilt)

    def bars_step() -> None:
        # Keep the source check and writes together while another process may switch sources.
        with lake_lock(lake.root):
            bars_from = _settled_source(lake, "daily_bars", primary(roles, "daily_bars"), report)
            if bars_from == yahoo.NAME:
                yahoo_actions = primary(roles, "corporate_actions") == yahoo.NAME
                if yahoo_actions:
                    yahoo_actions = (
                        _settled_source(lake, "corporate_actions", yahoo.NAME, report) == yahoo.NAME
                    )
                _fetch_watchlist(
                    lake, fetcher, report, moment, actions=yahoo_actions, progress=progress
                )
            elif bars_from is not None:
                bar_refresh.fetch_sessions(
                    lake,
                    fetcher,
                    report,
                    roles,
                    since or moment.date() - bar_refresh.LOOKBACK,
                    moment,
                )

    def closes_step() -> None:
        if (
            primary(roles, "daily_bars") != alpaca.NAME
            or primary(roles, "official_closes") != alpaca.NAME
        ):
            return
        with lake_lock(lake.root):
            if stored_sources(lake, "daily_bars") == {alpaca.NAME}:
                fetch_official_closes(
                    lake,
                    fetcher,
                    report,
                    since or moment.date() - bar_refresh.LOOKBACK,
                    progress=progress,
                )

    def actions_step() -> None:
        if primary(roles, "corporate_actions") != massive.NAME:
            return
        with lake_lock(lake.root):
            source = _settled_source(lake, "corporate_actions", massive.NAME, report)
            wanted = actions if actions is not None else due(lake, "corporate_actions", moment)
            if wanted and source == massive.NAME:
                _refresh_actions(lake, fetcher, report, roles, progress)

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
        ("adjustment factors", lambda: _rederive_factors(lake, report)),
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
    """Resolve the lake's SEC scope and add its refresh result to the update report."""
    try:
        scope = config.sec_scope(lake.root)
        ciks = sec_lake.followed(
            lake, fetcher, config.watchlist(lake.root) if scope == "watchlist" else None
        )
    except FetchError as exc:
        report.failures.append(f"sec: not refreshed ({exc})")
        return
    if not ciks:
        report.notes.append("sec: the configured scope matches no issuers")
        return
    done = sec_lake.sync(
        lake,
        fetcher,
        ciks,
        include_facts=primary(roles, "financial_facts") is not None,
        force_fill=fill,
        now=moment,
        progress=progress,
    )
    report.commits.extend(done.commits)
    report.notes.extend(note for note in done.notes if note != done.blocked)
    if done.blocked is not None:
        report.failures.append(f"sec: {done.blocked.removeprefix('sec ')}")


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
    end: date | None = None,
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
    if end is not None:
        final = min(final, end)
    floor = start or date(2016, 1, 1)
    stored = Lake.load(
        lake,
        "daily_bars",
        where=pl.col("symbol").is_in(symbols),
        columns=["symbol", "date", "flags"],
    )
    last = dict(stored.group_by("symbol").agg(pl.col("date").max()).iter_rows())
    redo = set(stored.filter(pl.col("flags").list.contains(GUESSED))["symbol"].unique().to_list())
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
        [chart_request(symbol, begin, final) for symbol, begin in asks.items()]
    )
    bars, events = [], []
    for (symbol, begin), answer in zip(asks.items(), answers, strict=True):
        if isinstance(answer, FetchError):
            reason = (
                "not on Yahoo (delisted, or not its ticker)" if answer.status == 404 else answer
            )
            report.notes.append(f"{symbol}: {reason}")
            if answer.status != 404:
                report.failures.append(f"Yahoo {symbol}: {answer}")
            continue
        found, happened = parse_chart(answer, symbol)
        bars.append(found.filter(pl.col("date").is_between(begin, final)))
        if actions and happened.height:
            events.append(happened.filter(pl.col("ex_date") >= begin))
    rows = pl.concat(bars) if bars else pl.DataFrame()
    with lake.write(f"watchlist-{moment:%Y%m%d}") as write:
        if rows.height:
            accepted = write.put("daily_bars", rows.with_columns(source=pl.lit(yahoo.NAME)))
            if accepted != rows.height:
                report.failures.append(f"Yahoo daily bars: {rows.height - accepted} rejected rows")
        if actions:
            if events:
                happened = pl.concat(events, how="diagonal").with_columns(source=pl.lit(yahoo.NAME))
                numbered = corporate_actions.number(happened)
                accepted = write.put("corporate_actions", numbered)
                if accepted != numbered.height:
                    report.failures.append(
                        f"Yahoo corporate actions: {numbered.height - accepted} rejected rows"
                    )
            write.empty("corporate_actions", [refreshed_label(moment.date())])
        commit = write.commit(message=f"watchlist {moment.date()}")
    if commit is not None:
        report.commits.append(commit)
        if "daily_bars" in commit.rows or "corporate_actions" in commit.rows:
            _rederive_factors(lake, report)
    progress(f"watchlist: {len(symbols)} tickers, {rows.height:,} bars")


def _rederive_factors(lake: Lake, report: Report) -> None:
    """Recompute when inputs changed, including after an interrupted update or backfill."""
    with lake_lock(lake.root):
        revisions = {row["dataset"]: row["committed_at"] for row in lake.revisions()}
        if "corporate_actions" not in revisions:
            return
        latest_input = max(revisions[name] for name in _FACTOR_INPUTS & revisions.keys())
        with lake.catalog() as catalog:
            checks = attempted(catalog, "adj_factors")
        checked = checks.filter(
            (pl.col("period") == _FACTORS_COMPUTED) & (pl.col("outcome") == "complete")
        )["at"].max()
        if (
            max(
                filter(None, (checked, revisions.get("adj_factors"))),
                default=datetime.min.replace(tzinfo=UTC),
            )
            >= latest_input
        ):
            return
        actions = Lake.load(lake, "corporate_actions")
        factors = adj_factors.derive(actions, closes(lake), Lake.load(lake, "symbol_history"))
        with lake.write("adjustment-factors") as write:
            write.replace("adj_factors", factors)
            write.complete("adj_factors", [_FACTORS_COMPUTED])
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
        report.failures.append(f"corporate actions: not refreshed ({exc})")
        return
    with lake_lock(lake.root):
        if since is None:
            actions = fresh
        else:
            actions = corporate_actions.merge(Lake.load(lake, "corporate_actions"), fresh, since)
        factors = adj_factors.derive(actions, closes(lake), Lake.load(lake, "symbol_history"))
        with lake.write(f"actions-{date.today():%Y%m%d}") as write:
            write.replace("corporate_actions", actions)
            write.empty("corporate_actions", [refreshed_label(date.today())])
            write.replace("adj_factors", factors)
            write.complete("adj_factors", [_FACTORS_COMPUTED])
            commit = write.commit(message="corporate actions")
    if commit is not None:
        report.commits.append(commit)
    progress(f"corporate actions: {actions.height:,} events, {factors.height:,} factor rows")


def backfill(
    lake: Lake,
    fetcher: Fetcher,
    start: date,
    end: date | None = None,
    *,
    now: datetime | None = None,
    uncovered: bool = False,
    roles: list[Assignment] | None = None,
    progress: Callable[[str], None] = lambda line: None,
) -> Report:
    """Backfill the configured Alpaca lake and refresh its adjustment factors."""
    moment = now or datetime.now(UTC)
    report = Report()
    with lake_lock(lake.root):
        if _settled_source(lake, "daily_bars", alpaca.NAME, report) is None:
            report.failures.append(
                "daily bars: the stored source must be replaced before backfilling from Alpaca"
            )
            return report
        bar_refresh.backfill(
            lake,
            fetcher,
            report,
            roles if roles is not None else roles_for(fetcher),
            start,
            end,
            moment=moment,
            uncovered=uncovered,
            progress=progress,
        )
        report.requests = dict(fetcher.requests)
        _rederive_factors(lake, report)
    return report


def replace_sources(
    lake: Lake,
    fetcher: Fetcher,
    roles: list[Assignment],
    start: date,
    end: date | None = None,
    *,
    now: datetime | None = None,
    progress: Callable[[str], None] = lambda _line: None,
) -> Report:
    """Prepare replacement data and publish the source switch in one snapshot."""
    moment = now or datetime.now(UTC)
    if end is not None and end < start:
        raise ValueError("--end must be on or after --start")
    report = Report()
    bars_from = primary(roles, "daily_bars")
    actions_from = primary(roles, "corporate_actions")
    with lake_lock(lake.root):
        base = lake.snapshot()
        changed = {
            dataset
            for dataset, chosen in (("daily_bars", bars_from), ("corporate_actions", actions_from))
            if chosen is not None
            and (stored := stored_sources(lake, dataset))
            and stored != {chosen}
        }
    if not changed:
        report.notes.append("nothing to replace: every table already comes from its source")
        return report
    for dataset in sorted(changed):
        source = primary(roles, dataset)
        if source not in fetcher.policies:
            report.failures.append(f"{dataset}: the new source {source} is unavailable")
    if report.failures:
        return report

    replacing_bars = "daily_bars" in changed
    replacing_actions = "corporate_actions" in changed
    yahoo_bars = replacing_bars and bars_from == yahoo.NAME
    yahoo_actions = replacing_actions and actions_from == yahoo.NAME
    parent = lake.root / "staging"
    parent.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix="replace-", dir=parent) as tmp:
        staged = Lake.init(Path(tmp), lake.registry)
        settings = lake.root / config.LAKE_FILE
        if settings.is_file():
            copyfile(settings, staged.root / config.LAKE_FILE)
        with staged.write("reference-data") as write:
            for dataset in ("trading_calendar", "symbol_history", "securities"):
                write.replace(dataset, Lake.load(lake, dataset, snapshot=base))
            write.commit()
        fetched = Report()
        if yahoo_bars or yahoo_actions:
            _fetch_watchlist(
                staged,
                fetcher,
                fetched,
                moment,
                actions=yahoo_actions,
                start=start,
                end=end,
                progress=progress,
            )
        if replacing_bars and bars_from == alpaca.NAME:
            filled = backfill(
                staged, fetcher, start, end, now=moment, roles=roles, progress=progress
            )
            fetched.notes.extend(filled.notes)
            fetched.failures.extend(filled.failures)
            fetched.missing.extend(filled.missing)
            if (
                not (fetched.failures or fetched.missing)
                and primary(roles, "official_closes") == alpaca.NAME
            ):
                fetch_official_closes(staged, fetcher, fetched, start, end, progress=progress)
        if (
            not (fetched.failures or fetched.missing)
            and replacing_actions
            and actions_from == massive.NAME
        ):
            _refresh_actions(staged, fetcher, fetched, roles, progress)
        report.requests = dict(fetcher.requests)
        report.notes.extend(fetched.notes)
        report.failures.extend(fetched.failures)
        report.missing.extend(fetched.missing)
        if report.failures or report.missing:
            return report
        tables = {dataset: Lake.load(staged, dataset) for dataset in sorted(changed)}
        if yahoo_bars:
            _check_yahoo_replacement(lake, staged, base, start, end, report)
        elif yahoo_actions and Lake.load(staged, "daily_bars", columns=["symbol"]).is_empty():
            report.failures.append("Yahoo returned no bars for the configured watchlist")
        for dataset, rows in tables.items():
            if rows.is_empty() and (dataset == "daily_bars" or actions_from == massive.NAME):
                report.failures.append(f"{dataset}: the new source returned no rows")
        if report.failures:
            return report
        empty_closes: list[str] = []
        if replacing_bars:
            tables["official_closes"] = Lake.load(staged, "official_closes")
            with staged.catalog() as catalog:
                outcomes = attempted(catalog, "official_closes")
            empty_closes = outcomes.filter(pl.col("outcome") == "empty")["period"].to_list()
        commit = _publish_sources(lake, base, tables, empty_closes, moment)
    if commit is not None:
        report.commits.append(commit)
    return report


def _check_yahoo_replacement(
    lake: Lake, staged: Lake, base: int, start: date, end: date | None, report: Report
) -> None:
    keys = ["date", "symbol"]
    new = Lake.load(staged, "daily_bars", columns=keys)
    if new.is_empty():
        report.failures.append("Yahoo returned no bars for the configured watchlist")
        return
    old = Lake.load(
        lake,
        "daily_bars",
        start=start,
        end=end,
        snapshot=base,
        columns=keys,
        where=pl.col("symbol").is_in(config.watchlist(staged.root)),
    )
    missing = old.join(new, on=keys, how="anti")
    if missing.height:
        symbols = ", ".join(sorted(missing["symbol"].unique()))
        report.failures.append(
            f"Yahoo replacement is missing {missing.height:,} stored bars: {symbols}"
        )


def _publish_sources(
    lake: Lake,
    base: int,
    tables: dict[str, pl.DataFrame],
    empty_closes: list[str],
    moment: datetime,
) -> Commit | None:
    with lake_lock(lake.root):
        if lake.snapshot() != base:
            raise ValueError(
                "the lake changed during source replacement; retry with the latest snapshot"
            )
        bars = tables.get("daily_bars")
        prices = (
            closes(lake)
            if bars is None
            else closing_prices(
                bars.select("symbol", "date", "close"),
                tables["official_closes"].select("symbol", "date", "price"),
            )
        )
        actions = tables.get("corporate_actions")
        if actions is None:
            actions = Lake.load(lake, "corporate_actions")
        factors = adj_factors.derive(actions, prices, Lake.load(lake, "symbol_history"))
        with lake.write(f"replace-{moment:%Y%m%d}") as write:
            for dataset, rows in {**tables, "adj_factors": factors}.items():
                if write.replace(dataset, rows) != rows.height:
                    raise ValueError(f"{dataset}: replacement contains rejected rows")
            write.complete("adj_factors", [_FACTORS_COMPUTED])
            if bars is not None:
                for day, pending in bar_coverage.pending(lake).items():
                    bar_coverage.record(write, day, pending, None)
                with lake.catalog() as catalog:
                    attempts = attempted(catalog, "official_closes")
                write.complete(
                    "official_closes", sorted(set(attempts["period"]) - set(empty_closes))
                )
                write.empty("official_closes", empty_closes)
            return write.commit(
                message=f"replaced {', '.join(tables)} with their configured sources"
            )
