"""Bringing the lake up to date: derive what is computed, fetch what is missing."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

import polars as pl
from equitylake_core.app.steps import Outcome, Recorder, Status, Step, execute
from equitylake_core.coverage import attempted
from equitylake_core.lake import Commit, Lake
from equitylake_core.lock import lake_lock
from equitylake_core.raw import RawArchive
from equitylake_core.source import Fetcher, FetchError, gather

from usequity import access, config
from usequity.datasets import (
    corporate_actions,
)
from usequity.datasets.daily_bars import closes as bar_closes
from usequity.datasets.daily_bars import coverage as bar_coverage
from usequity.datasets.daily_bars.spec import GUESSED
from usequity.datasets.official_closes.prices import factors as derive_factors
from usequity.health import Report, due, final_session, lost_periods, refreshed_label
from usequity.maintenance import retention
from usequity.market import roles as market_roles
from usequity.market import vendors
from usequity.plugins import WatchlistBars, split_answer, watchlist_vendor
from usequity.roles import Assignment, lost, primary, resolve
from usequity.sources import alpaca, massive, sec
from usequity.steps import bars as bar_refresh
from usequity.steps import derivations
from usequity.steps import sec as sec_lake
from usequity.steps.actions import rederive as _rederive_factors
from usequity.steps.actions import refresh as _refresh_actions
from usequity.steps.bars import fetch_official_closes
from usequity.steps.breadth import rederive as _rederive_breadth
from usequity.steps.calendar import commit as _derive
from usequity.steps.cover import refresh as _refresh_cover
from usequity.steps.events import rederive as _rederive_events
from usequity.steps.fails import rederive as _rederive_cusips
from usequity.steps.fails import refresh as _refresh_fails
from usequity.steps.filing_events import rederive as _rederive_filing_events
from usequity.steps.holdings import refresh as _refresh_holdings
from usequity.steps.identity import refresh as _refresh_identity
from usequity.steps.industry import record as _record_industry
from usequity.steps.insider import refresh as _refresh_insider
from usequity.steps.insider import refresh_history
from usequity.steps.macro import refresh as _refresh_macro
from usequity.steps.rates import refresh as _refresh_rates
from usequity.steps.returns import rederive as _rederive_returns
from usequity.steps.shares import rederive as _rederive_shares
from usequity.steps.short import refresh_interest as _refresh_short_interest
from usequity.steps.short import refresh_volume as _refresh_short_volume
from usequity.steps.valuation import rederive as _rederive_valuation


def fetcher_for(lake: Lake) -> Fetcher | None:
    """A fetcher for the sources this lake may ask, archiving under the lake; ``None`` if none."""
    policies = access.policies(lake.root)
    if not policies:
        return None
    return Fetcher(policies, archive=RawArchive(lake.root), pacing=config.pacing_path())


def roles_for(fetcher: Fetcher | None) -> list[Assignment]:
    """Fill every role from the vendors *fetcher* may ask, as a lake with no settings would."""
    names = set(fetcher.policies) if fetcher is not None else set()
    usable = {name: "" if name in names else "not configured" for name in vendors()}
    return resolve(market_roles(), usable, {})


# Keep the same topological order for scheduled steps, repairs and partial syncs.
_PRICE_STEPS = (
    ("adjustment factors", _rederive_factors),
    ("security events", _rederive_events),
    ("returns", _rederive_returns),
    ("shares outstanding", _rederive_shares),
    ("market breadth", _rederive_breadth),
    ("valuation metrics", _rederive_valuation),
)


def finish_prices(lake: Lake, report: Report) -> None:
    """Finish even a no-op retry: an earlier writer may have stopped after publishing prices."""
    with lake_lock(lake.root):
        for _, compute in _PRICE_STEPS:
            compute(lake, report)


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
    recorder: Recorder | None = None,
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

    The fetches are core steps (`equitylake_core.app.steps`): each ends in a
    status of its own (``report.outcomes``, and *recorder*'s run table), one
    that fails leaves the others running, and retention runs only when none
    failed.
    """
    moment = now or datetime.now(UTC)
    report = Report()
    roles = roles if roles is not None else roles_for(fetcher)
    derived = _derive(lake, moment.date())
    if derived is not None:
        report.commits.append(derived)
    if fetcher is None:
        report.notes.append("no source is configured: only computed datasets were updated")
        finish_prices(lake, report)
        _rederive_cusips(lake, report)
        _rederive_filing_events(lake, report)
        return report
    report.notes.extend(lost(roles))

    def identity_step() -> str | None:
        if primary(roles, "securities") is None:
            return "no_source"
        if not (identity or (identity is None and due(lake, "securities", moment))):
            return "not_due"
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
            watch = watchlist_vendor(bars_from)
            if bars_from is not None and watch is not None:
                with_actions = primary(roles, "corporate_actions") == bars_from
                if with_actions:
                    with_actions = (
                        _settled_source(lake, "corporate_actions", bars_from, report) == bars_from
                    )
                _fetch_watchlist(
                    lake,
                    fetcher,
                    report,
                    moment,
                    bars_from,
                    watch,
                    actions=with_actions,
                    progress=progress,
                )
            elif bars_from is not None:
                bar_refresh.fetch_sessions(
                    lake,
                    fetcher,
                    report,
                    roles,
                    since or moment.date() - bar_refresh.LOOKBACK,
                    moment,
                    resume=since is None,
                )

    def closes_step() -> str | Outcome | None:
        if (
            primary(roles, "daily_bars") != alpaca.NAME
            or primary(roles, "official_closes") != alpaca.NAME
        ):
            return "no_source"
        # Only the daily bars step has reported missing sessions so far.
        # Still process the days with bars, including partially filled ones.
        upstream = report.missing.copy()
        with lake_lock(lake.root):
            if stored_sources(lake, "daily_bars") == {alpaca.NAME}:
                fetch_official_closes(
                    lake,
                    fetcher,
                    report,
                    since or moment.date() - bar_refresh.LOOKBACK,
                    resume=since is None,
                    progress=progress,
                    archive=True,
                )
        if upstream:
            dates = ", ".join(day.isoformat() for day in upstream)
            return Outcome(Status.DEGRADED, "incomplete_bars", f"Daily bars incomplete for {dates}")
        return None

    def actions_step() -> str | None:
        if primary(roles, "corporate_actions") != massive.NAME:
            return "no_source"
        with lake_lock(lake.root):
            source = _settled_source(lake, "corporate_actions", massive.NAME, report)
            wanted = actions if actions is not None else due(lake, "corporate_actions", moment)
            if source != massive.NAME:
                return "source_unsettled"
            if not wanted:
                return "not_due"
            _refresh_actions(lake, fetcher, report, roles, progress)
            return None

    def cover_step() -> str | None:
        if primary(roles, "cover_pages") is None or sec.NAME not in fetcher.policies:
            return "no_source"
        _refresh_cover(lake, fetcher, report, progress=progress)
        return None

    def insider_step() -> str | None:
        if primary(roles, "insider_transactions") is None or sec.NAME not in fetcher.policies:
            return "no_source"
        _refresh_insider(lake, fetcher, report, progress=progress)
        return None

    def history_step() -> str | Outcome:
        current = report.insider_xml.get("current")
        if current is None or current["failed"]:
            return "no_current_batch"
        start = len(report.notes)
        refresh_history(lake, fetcher, report, moment, progress=progress)
        delayed = any(
            stats["failed"] or stats["deferred"]
            for name, stats in report.insider_xml.items()
            if name != "current"
        )
        return Outcome(
            Status.DEGRADED if delayed else Status.SUCCESS,
            "xml_retry" if delayed else None,
            "\n".join(report.notes[start:]),
        )

    def short_volume_step() -> str | None:
        if primary(roles, "short_volume") is None:
            return "no_source"
        _refresh_short_volume(lake, fetcher, report, moment, progress=progress)
        return None

    def short_interest_step() -> str | None:
        if primary(roles, "short_interest") is None:
            return "no_source"
        _refresh_short_interest(lake, fetcher, report, progress=progress)
        return None

    def fails_step() -> str | None:
        if primary(roles, "fails_to_deliver") is None or sec.NAME not in fetcher.policies:
            return "no_source"
        _refresh_fails(lake, fetcher, report, progress=progress)
        return None

    def holdings_step() -> str | None:
        if primary(roles, "institutional_holdings") is None or sec.NAME not in fetcher.policies:
            return "no_source"
        _refresh_holdings(lake, fetcher, report, progress=progress)
        return None

    def sec_step() -> str | None:
        if primary(roles, "filings") is None:
            return "no_source"
        _refresh_sec(lake, fetcher, report, roles, moment, fill_sec, progress)
        return None

    def rates_step() -> str | None:
        if primary(roles, "treasury_rates") is None:
            return "no_source"
        if not due(lake, "treasury_rates", moment):
            return "not_due"
        _refresh_rates(lake, fetcher, report, moment, progress)
        return None

    def macro_step() -> str | None:
        if primary(roles, "macro_indicators") is None:
            return "no_source"
        if not due(lake, "macro_indicators", moment):
            return "not_due"
        _refresh_macro(lake, fetcher, report, moment, progress)
        return None

    def retention_step() -> None:
        done = retention.apply(lake, now=moment)
        if done.expired or done.files_deleted or done.orphans_deleted:
            report.notes.append(
                f"retention: {done.expired} snapshot(s) expired, "
                f"{done.files_deleted + done.orphans_deleted} file(s) deleted"
            )
        elif done.skipped:
            report.notes.append(f"retention: skipped ({done.skipped})")

    # Each fetch stands alone: one that fails is reported and the others still run,
    # so a fault in one dataset does not leave every other one stale.
    fetches = (
        ("security identity", identity_step),
        ("daily bars", bars_step),
        ("official closes", closes_step),
        ("corporate actions", actions_step),
        ("sec", sec_step),
        ("filing events", lambda: _rederive_filing_events(lake, report)),
        ("industry classification", lambda: _record_industry(lake, report, moment)),
        ("cover pages", cover_step),
        *((name, lambda fn=compute: fn(lake, report)) for name, compute in _PRICE_STEPS),
        ("insider transactions", insider_step),
        ("institutional holdings", holdings_step),
        ("fails to deliver", fails_step),
        ("security cusips", lambda: _rederive_cusips(lake, report)),
        ("short volume", short_volume_step),
        ("short interest", short_interest_step),
        ("treasury rates", rates_step),
        ("macro indicators", macro_step),
        ("insider history", history_step),
    )
    steps = [Step(name, _reported(body, report)) for name, body in fetches]
    steps.append(
        Step("retention", _reported(retention_step, report), tuple(name for name, _ in fetches))
    )
    report.outcomes = execute(steps, recorder)
    for name, outcome in report.outcomes.items():
        if outcome.status == Status.FAILED and outcome.reason == "execution_error":
            report.failures.append(f"{name}: failed\n{outcome.detail}")
    report.requests = dict(fetcher.requests)
    return report


def _reported(body: Callable[[], object], report: Report) -> Callable[[], Outcome]:
    """A step from *body*, which reports into the shared *report*.

    Keep each step's missing dates and diagnostic notes in the journal even
    when a later step interrupts the run. Failures take priority over gaps.
    """

    def run() -> Outcome:
        commits, failures = len(report.commits), len(report.failures)
        missing, notes = len(report.missing), len(report.notes)
        skipped = body()
        unresolved = report.missing[missing:]
        if unresolved:
            # Several datasets may still owe the same session.
            report.missing[:] = list(dict.fromkeys(report.missing))
        made = report.commits[commits:]
        snapshots = tuple(commit.snapshot for commit in made)
        rows = sum(sum(commit.rows.values()) for commit in made)
        added = report.failures[failures:]
        if added:
            return Outcome(Status.FAILED, "reported", "\n".join(added), rows, snapshots)
        if unresolved:
            dates = ", ".join(day.isoformat() for day in unresolved)
            detail = "\n".join([f"Missing sessions: {dates}", *report.notes[notes:]])
            return Outcome(Status.DEGRADED, "missing_sessions", detail, rows, snapshots)
        if isinstance(skipped, Outcome):
            return Outcome(skipped.status, skipped.reason, skipped.detail, rows, snapshots)
        if isinstance(skipped, str):
            return Outcome.skipped(skipped)
        return Outcome.success(rows=rows, snapshots=snapshots)

    return run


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
    """The vendors the stored rows of *dataset* came from."""
    rows = Lake.load(lake, dataset, columns=["source"])
    if rows.is_empty() or "source" not in rows.columns:
        return set()
    return set(rows["source"].drop_nulls().unique().to_list())


def _compatible_sources(dataset: str, chosen: str, stored: set[str]) -> bool:
    # The primary action feed is augmented by split checks, exchange
    # notices and terms read from issuer filings.
    if dataset == "corporate_actions" and chosen == massive.NAME:
        return stored <= {massive.NAME, alpaca.NAME, "nasdaq", "sec"}
    return stored == {chosen}


def _settled_source(lake: Lake, dataset: str, chosen: str | None, report: Report) -> str | None:
    """*chosen*, unless the stored rows came from another vendor: one table, one source.

    Moving a table to another vendor (a key added, a key gone) is a deliberate
    replacement, ``useq sync --start ... --replace``, never a quiet mix.
    """
    if chosen is None:
        return None
    stored = stored_sources(lake, dataset)
    if not stored or _compatible_sources(dataset, chosen, stored):
        return chosen
    report.notes.append(
        f"{dataset}: its rows come from {', '.join(sorted(stored))} and this lake now takes them "
        f"from {chosen}; not mixed. Run `useq sync --start 2016-01-01 --replace` to "
        "replace them, or turn the new source off in lake.toml"
    )
    return None


def _fetch_watchlist(
    lake: Lake,
    fetcher: Fetcher,
    report: Report,
    moment: datetime,
    vendor: str,
    watch: WatchlistBars,
    *,
    actions: bool,
    ledger: Lake | None = None,
    start: date | None = None,
    end: date | None = None,
    progress: Callable[[str], None] = lambda _line: None,
) -> None:
    """Bars (and, with *actions*, splits and dividends) of the watchlist's tickers from *vendor*.

    Each ticker is asked from a little before its last stored session, or
    from *start* (2016) when nothing is stored or its rows still rest on a
    spin-off the vendor may not have applied yet. One snapshot for the lot.
    """
    symbols = config.watchlist(lake.root)
    final = final_session(lake, moment)
    if not symbols:
        report.notes.append(
            f"daily_bars: {vendor} fills only a watchlist; list tickers under [watchlist] "
            "symbols in lake.toml"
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
        columns=["symbol", "trade_date", "flags"],
    )
    last = dict(stored.group_by("symbol").agg(pl.col("trade_date").max()).iter_rows())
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
    due = {symbol: begin for symbol, begin in asks.items() if begin <= final}
    # An actions-only source switch also downloads bars. Its staging
    # lake lacks the original ledger, so consult that ledger explicitly.
    excluded = lost_periods(ledger if ledger is not None else lake, "daily_bars")
    first = min(due.values())
    if any(first <= date.fromisoformat(d) <= final for d in excluded):
        report.failures.append(
            "watchlist: cannot split adjusted history across lost daily_bars sessions"
        )
        return
    gaps = pl.DataFrame(
        {"period": [final.isoformat()] * len(due), "entity": list(due)},
        schema={"period": pl.String, "entity": pl.String},
    )
    gathered = gather(fetcher, watch.source(due, final, actions), gaps)
    failed = {
        exc.request.cells[0][1] if exc.request.cells else exc.request.key.split("/")[1]: exc
        for exc in gathered.failed
    }
    for symbol in due:
        answer = failed.get(symbol)
        if answer is None:
            continue
        reason = watch.absent if answer.status == 404 else answer
        report.notes.append(f"{symbol}: {reason}")
        if answer.status != 404:
            report.failures.append(f"{vendor} {symbol}: {answer}")
    bars, happened = split_answer(gathered.rows)
    rows = bars
    events = [happened] if actions and happened.height else []
    with lake.write(f"watchlist-{moment:%Y%m%d}") as write:
        if rows.height:
            accepted = bar_closes.put(write, lake, rows.with_columns(source=pl.lit(vendor)))
            if accepted != rows.height:
                report.failures.append(
                    f"{vendor} daily bars: {rows.height - accepted} rejected rows"
                )
        if actions:
            if events:
                happened = pl.concat(events, how="diagonal").with_columns(source=pl.lit(vendor))
                numbered = corporate_actions.number(happened)
                accepted = write.put("corporate_actions", numbered)
                if accepted != numbered.height:
                    report.failures.append(
                        f"{vendor} corporate actions: {numbered.height - accepted} rejected rows"
                    )
            write.empty("corporate_actions", [refreshed_label(moment.date())])
        commit = write.commit(message=f"watchlist {moment.date()}")
    if commit is not None:
        report.commits.append(commit)
        if "daily_bars" in commit.rows or "corporate_actions" in commit.rows:
            _rederive_factors(lake, report)
    progress(f"watchlist: {len(symbols)} tickers, {rows.height:,} bars")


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
        derived = _derive(lake, moment.date())
        if derived is not None:
            report.commits.append(derived)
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
        finish_prices(lake, report)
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
            and not _compatible_sources(dataset, chosen, stored)
        }
    if not changed:
        finish_prices(lake, report)
        report.notes.append("nothing to replace: every table already comes from its source")
        return report
    for dataset in sorted(changed):
        source = primary(roles, dataset)
        if source not in fetcher.policies:
            report.failures.append(f"{dataset}: the new source {source} is unavailable")
    if report.failures:
        return report

    replacing_bars = "daily_bars" in changed
    if replacing_bars and lost_periods(lake, "daily_bars", "official_closes"):
        report.failures.append(
            "cannot replace prices with active lost daily_bars or official_closes sessions"
        )
        return report
    replacing_actions = "corporate_actions" in changed
    watch_bars = replacing_bars and watchlist_vendor(bars_from) is not None
    watch_actions = replacing_actions and watchlist_vendor(actions_from) is not None
    watched = bars_from if watch_bars else actions_from
    parent = lake.root / "staging"
    parent.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix="replace-", dir=parent) as tmp:
        staged = Lake.init(Path(tmp), lake.registry)
        settings = lake.root / config.LAKE_FILE
        if settings.is_file():
            copyfile(settings, staged.root / config.LAKE_FILE)
        with staged.write("reference-data") as write:
            for dataset in ("trading_calendar", "security_attributes", "securities"):
                write.replace(dataset, Lake.load(lake, dataset, snapshot=base))
            write.commit()
        if replacing_bars:
            stored_days = Lake.load(lake, "daily_bars", snapshot=base, columns=["trade_date"])
            if stored_days.height:
                first = stored_days["trade_date"].min()
                last = stored_days["trade_date"].max()
                start = min(start, first)
                # No upper bound means through the latest finished session.
                if end is not None:
                    end = max(end, last)
        fetched = Report()
        watch = watchlist_vendor(watched)
        if (watch_bars or watch_actions) and watched is not None and watch is not None:
            _fetch_watchlist(
                staged,
                fetcher,
                fetched,
                moment,
                watched,
                watch,
                actions=watch_actions,
                ledger=lake,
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
        if replacing_bars:
            _check_replacement(lake, tables["daily_bars"], base, bars_from, watch_bars, report)
        if (
            not watch_bars
            and watch_actions
            and Lake.load(staged, "daily_bars", columns=["symbol"]).is_empty()
        ):
            report.failures.append(f"{watched} returned no bars for the configured watchlist")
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
    finish_prices(lake, report)
    return report


def _check_replacement(
    lake: Lake,
    bars: pl.DataFrame,
    base: int,
    vendor: str,
    watch: bool,
    report: Report,
) -> None:
    """A session with some rows can still be missing a previously served ticker."""
    keys = ["trade_date", "symbol"]
    scope = pl.col("symbol").is_in(config.watchlist(lake.root)) if watch else None
    old = Lake.load(lake, "daily_bars", snapshot=base, columns=keys, where=scope)
    if bars.is_empty():
        if watch:
            report.failures.append(f"{vendor} returned no bars for the configured watchlist")
        return
    missing = old.join(bars.select(keys), on=keys, how="anti")
    if missing.height:
        symbols = ", ".join(sorted(missing["symbol"].unique())[:20])
        report.failures.append(
            f"{vendor} replacement is missing {missing.height:,} stored bars: {symbols}"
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
        actions = tables.get("corporate_actions")
        if actions is None:
            actions = Lake.load(lake, "corporate_actions")
        history = Lake.load(lake, "security_attributes")
        bars = tables.get("daily_bars")
        factors = derive_factors(lake, actions, history, bars)
        with lake.write(f"replace-{moment:%Y%m%d}") as write:
            for dataset, rows in {**tables, "adj_factors": factors}.items():
                if write.replace(dataset, rows) != rows.height:
                    raise ValueError(f"{dataset}: replacement contains rejected rows")
            derivations.built(write, "adj_factors")
            if bars is not None:
                for day, pending in bar_coverage.pending(lake).items():
                    bar_coverage.record(write, day, pending, None)
                with lake.catalog() as catalog:
                    attempts = attempted(catalog, "official_closes")
                write.complete(
                    "official_closes", sorted(set(attempts["period"]) - set(empty_closes))
                )
                write.empty("official_closes", empty_closes)
                # The staged close fetch is a backfill, including sessions with no prints.
                periods = tables["official_closes"]["trade_date"].unique().to_list()
                bar_refresh.record_trades(
                    write, [day.isoformat() for day in periods] + empty_closes, archive=False
                )
            return write.commit(
                message=f"replaced {', '.join(tables)} with their configured sources"
            )
