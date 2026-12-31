"""``useq``: make a lake, keep it up to date, look at what it holds."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections.abc import Sequence
from contextvars import ContextVar
from datetime import UTC, date, datetime, time
from pathlib import Path

import click
import duckdb
from equitylake_core.app import cli as core_cli
from equitylake_core.catalog import CatalogError
from equitylake_core.lock import lake_lock

from usequity import (
    REGISTRY,
    USLake,
    __version__,
    access,
    config,
    health,
    jobs,
    lake_root,
    open_lake,
    schedule,
    versions,
)
from usequity.datasets.daily_bars import coverage as bar_coverage
from usequity.diagnostics import doctor, probes, readiness, verify
from usequity.maintenance import repair, retention, sec_snapshot, upgrade
from usequity.market import BUILT_IN_VENDORS, vendors
from usequity.query import research, sql
from usequity.query.adjust import ADJUST_MODES
from usequity.roles import primary
from usequity.schedule import daily_network
from usequity.services import lost
from usequity.steps import derivations
from usequity.steps.run import (
    Report,
    backfill,
    fetch_official_closes,
    fetcher_for,
    finish_prices,
    replace_sources,
    stored_sources,
    update,
)


def _init(args: argparse.Namespace) -> int:
    lake = USLake.init(lake_root(args.root), REGISTRY)
    config.write_lake_template(lake.root)
    print(f"lake ready at {lake.root}")
    return 0


def _demo(args: argparse.Namespace) -> int:
    from usequity import console, sample

    target = Path(args.dir or args.root or "sample-lake").expanduser()
    created = not (target / "catalog.sqlite").is_file()
    if created:
        sample.build(target)
    summary = sample.delisting_summary(target)
    without = summary["without"]
    with_delist = summary["with"]
    gap = with_delist - without
    status = "created" if created else "using existing"
    print(f"USEquity sample lake ({status}): {target.resolve()}")
    print()
    print(
        f"Equal-weight portfolio (Jan 2024, {summary['securities']} securities, "
        f"{summary['sessions']} sessions, daily rebalanced):"
    )
    print(
        f"  Last close only (ignoring delistings):  {without:+.2%}  "
        f"($10,000 -> ${10_000 * (1 + without):,.0f})"
    )
    print(
        f"  With delisting payouts (CRSP-style):    {with_delist:+.2%}  "
        f"($10,000 -> ${10_000 * (1 + with_delist):,.0f})"
    )
    print(f"  Delisting bias removed:                 {gap:+.2%}  (${10_000 * gap:+,.0f})")
    print()
    print("Delisting events in returns:")
    for row in summary["events"]:
        print(
            f"  {row['trade_date']}  {row['symbol']:<5}  "
            f"ret={row['ret']:+.2%}  delisting_return={row['delisting_return']:+.2%}  "
            f"basis={row['delisting_basis']}"
        )
    print()
    print("Next steps:")
    print(
        f'  SQL:     useq --root "{target}" query '
        '"SELECT symbol, trade_date, ret, delisting_return, delisting_basis '
        'FROM returns WHERE delisting_return IS NOT NULL ORDER BY trade_date"'
    )
    print(f'  Console: useq --root "{target}" serve --open')
    print(f'  MCP:     useq --root "{target}" mcp')
    if args.serve or args.open:
        print()
        console.serve(target, host=args.host, port=args.port, open_browser=bool(args.open))
    return 0


def _config(args: argparse.Namespace) -> int:
    root = lake_root(args.root)
    lake_file = root / config.LAKE_FILE
    credentials = config.credentials_path()
    print(f"lake         {root}" + ("" if root.is_dir() else "  (not made yet)"))
    print(f"settings     {lake_file}" + ("" if lake_file.is_file() else "  (none)"))
    print(f"credentials  {credentials}" + ("" if credentials.is_file() else "  (none)"))
    for state in access.source_states(root):
        print(f"source       {state.name}: {'used' if state.used else 'not used'}, {state.reason}")
    if config.LEGACY_SOURCES.is_file():
        print(
            f"note         {config.LEGACY_SOURCES} is no longer read; move its keys to {credentials}"
        )
    return 0


def _sources(args: argparse.Namespace) -> int:
    root = lake_root(args.root)
    print("vendors")
    known = vendors()
    for state in access.source_states(root):
        info = known.get(state.name)
        if info is None:
            print(f"  {state.name:<9} {'not usable':<11} {state.reason}")
            continue
        terms = ("official" if info.official else "unofficial") + (
            ", may be passed on" if info.redistributable else ", not to be passed on"
        )
        print(f"  {info.name:<9} {'usable' if state.used else 'not usable':<11} {state.reason}")
        print(f"  {'':<9} {info.title}; {terms}; free plan: {info.limits}")
    print()
    print("roles")
    for item in access.assignments(root):
        filled = item.source or "-"
        print(f"  {item.dataset:<18} {item.use.role:<11} {filled:<9} {item.use.gives}")
        if item.source is None and item.reason.startswith("no use without"):
            print(f"  {'':<18} {'':<11} {'':<9} ({item.reason})")
        elif item.source is None:
            print(f"  {'':<18} {'':<11} {'':<9} without it: {item.use.without} ({item.reason})")
    return 0


def _update(args: argparse.Namespace) -> int:
    lake = open_lake(args.root)
    started = datetime.now(UTC)
    code_versions = versions.running()
    # Recorded before anything runs and closed on every exit, holding the run
    # lock meanwhile: a run that dies reads as interrupted, not as running.
    with health.journal(lake.root).run(
        "update", code=code_versions, metadata={"since": args.since}
    ) as run:
        print(
            f"useq sync {started:%Y-%m-%d %H:%M:%S} UTC "
            f"(usequity {code_versions['usequity']}, core {code_versions['equitylake-core']})",
            flush=True,
        )
        report = _run_update(lake, args, run)
        code = _print_report(report)
        history = report.outcomes.get("insider history")
        delayed = history is not None and history.reason == "xml_retry" and code == 0
        # Historical 2003-2005 Form 4 XML catch-up retries are tracked on the
        # step itself without marking the whole daily sync as degraded.
        run.finish(
            health.run_status(code),
            "xml_retry" if delayed else (None if code == 0 else f"exit_{code}"),
            insider_xml=report.insider_xml,
            exit=code,
            snapshots=len(report.commits),
            missing=[day.isoformat() for day in report.missing],
            notes=len(report.notes),
            failed=[failure.split(":", 1)[0] for failure in report.failures],
        )
    retrying = daily_network.retry(lake.root / schedule.CLAIMS, code, report)
    if daily_network.scheduled_day() is not None and not retrying:
        _daily_check(lake, run.run_id, code_versions)
    elif daily_network.scheduled_day() is None and code == 0:
        _publish_session(lake, (), lake.snapshot())
    return code


def _publish_session(lake, issues: tuple[str, ...], snapshot: int) -> None:
    from usequity.query.release import AVAILABLE, session_release

    if not AVAILABLE:
        print("release      not written: needs equitylake-core 0.5 or later", flush=True)
        return
    session_release(lake.root, publish=True, issues=issues, checked_snapshot=snapshot)


def _daily_check(lake, origin_run: str, code_versions: dict) -> None:
    """Check the final snapshot while the daily job still holds its queue slot."""
    from usequity.query.release import blocking

    print(f"useq check after sync {origin_run}", flush=True)
    try:
        with health.journal(lake.root).run(
            "check", code=code_versions, metadata={"origin_run": origin_run}
        ) as check:
            found = verify.verify(lake)
            verify.save(found, lake.root)
            failures = found.failed
            warnings = sum(item.state == "warn" for item in found.checks)
            code = int(bool(failures))
            _publish_session(lake, blocking(found.findings), found.snapshot)
            check.finish(
                health.run_status(code),
                "findings" if failures else None,
                exit=code,
                snapshot=found.snapshot,
                failed=failures,
                warnings=warnings,
            )
            print(
                f"checked snapshot {found.snapshot}: {len(failures)} failed, {warnings} warnings",
                flush=True,
            )
    except Exception:
        # A check error must not overwrite the sync exit code or cause a network retry.
        logging.exception("Scheduled whole-lake check could not finish")


def _run_update(lake, args: argparse.Namespace, run=None):
    since = date.fromisoformat(args.since) if args.since else None
    fetcher = fetcher_for(lake)
    roles = access.assignments(lake.root)
    if args.actions and primary(roles, "corporate_actions") is None:
        raise ValueError("no source can fill corporate_actions: see `useq sources`")
    return update(
        lake,
        since=since,
        fetcher=fetcher,
        roles=roles,
        identity=True if args.identity else None,
        actions=True if args.actions else None,
        fill_sec=True if args.sec_fill else None,
        progress=lambda line: print(line, flush=True),
        recorder=run,
    )


def _print_report(report) -> int:
    for failure in getattr(report, "failures", []):
        print(failure, file=sys.stderr)
    for commit in report.commits:
        for dataset, rows in commit.rows.items():
            partitions = ", ".join(commit.partitions[dataset]) or "all"
            print(f"snapshot {commit.snapshot}  {dataset}: {rows:,} rows in {partitions}")
        for dataset, reasons in commit.rejected.items():
            for reason, rows in reasons.items():
                print(f"snapshot {commit.snapshot}  {dataset}: {rows:,} row(s) left out ({reason})")
    for note in report.notes:
        print(note)
    if report.requests:
        sent = ", ".join(f"{source} {count}" for source, count in sorted(report.requests.items()))
        print(f"requests: {sent}")
    if getattr(report, "failures", []):
        print(f"{len(report.failures)} step(s) failed; the others ran")
        return 3
    if report.missing:
        print("still missing: " + ", ".join(day.isoformat() for day in report.missing))
        return 2
    if not report.commits:
        print("up to date")
    return 0


def _backfill(args: argparse.Namespace) -> int:
    lake = open_lake(args.root)
    fetcher = fetcher_for(lake)
    roles = access.assignments(lake.root)
    if fetcher is None or primary(roles, "daily_bars") is None:
        raise ValueError("no source can fill daily_bars: see `useq sources`")
    start = date.fromisoformat(args.start)
    end = date.fromisoformat(args.end) if args.end else None
    if end is not None and end < start:
        raise ValueError("--end must be on or after --start")
    if args.replace:
        report = replace_sources(
            lake,
            fetcher,
            roles,
            start,
            end,
            progress=lambda line: print(line, flush=True),
        )
        if report.failures or report.missing:
            print("source replacement was not published", file=sys.stderr)
        return _print_report(report)
    if primary(roles, "daily_bars") != "alpaca":
        raise ValueError("filling past sessions needs Alpaca; a watchlist lake fills with `sync`")
    if args.official_closes:
        if primary(roles, "official_closes") != "alpaca":
            raise ValueError("official close backfill needs its Alpaca source enabled")
        report = Report()
        with lake_lock(lake.root):
            stored = stored_sources(lake, "daily_bars")
            if stored and stored != {"alpaca"}:
                raise ValueError("official close backfill needs daily bars sourced from Alpaca")
            sessions = fetch_official_closes(
                lake,
                fetcher,
                report,
                start,
                end,
                progress=lambda line: print(line, flush=True),
            )
            finish_prices(lake, report)
        print(f"{sessions:,} session(s) of official closes fetched")
        return _print_report(report)
    report = backfill(
        lake,
        fetcher,
        start,
        end,
        uncovered=args.uncovered,
        roles=roles,
        progress=lambda line: print(line, flush=True),
    )
    if report.failures:
        return _print_report(report)
    for note in report.notes:
        print(note)
    rows = sum(commit.rows.get("daily_bars", 0) for commit in report.commits)
    writes = sum("daily_bars" in commit.rows for commit in report.commits)
    print(f"{writes} daily bar write(s), {rows:,} rows in their partitions")
    if report.missing:
        print(f"{len(report.missing)} session(s) still owe bars")
        return 2
    return 0


def _mark_lost(args: argparse.Namespace) -> int:
    lake = open_lake(args.root)
    start = date.fromisoformat(args.start)
    end = date.fromisoformat(args.end) if args.end else start
    found = lost.mark_lost(
        lake,
        args.dataset,
        start,
        end,
        reason=args.reason,
        apply=args.apply,
        withdraw=args.withdraw,
    )
    window = f"{args.dataset} {start} to {end}"
    if found.action == "mark_lost":
        shown = ", ".join(f"{state} {n:,}" for state, n in found.states.items()) or "no cells"
        print(f"{window}: {shown}")
    verb = "owe again" if args.withdraw else "mark lost"
    if not found.cells:
        print(f"nothing to {verb}")
        return 0
    for period, entity in found.cells[: lost.SAMPLE]:
        print(f"  {period}{' ' + entity if entity else ''}")
    if len(found.cells) > lost.SAMPLE:
        print(f"  ... and {len(found.cells) - lost.SAMPLE:,} more")
    if not found.applied:
        print(f"{len(found.cells):,} cell(s) to {verb}; add --apply to record it")
        return 0
    print(f"{len(found.cells):,} cell(s): {verb}, run {found.run}, snapshot {found.snapshot}")
    return 0


def _clean(args: argparse.Namespace) -> int:
    lake = open_lake(args.root)
    done = retention.apply(lake, keep=args.keep, keep_days=args.keep_days, dry_run=args.dry_run)
    freed = "" if done.bytes_freed is None else f" ({done.bytes_freed / 1e6:,.0f} MB unused)"
    print(
        f"{done.snapshots} snapshot(s): keep {done.kept}, expire {done.expired}{freed}; "
        f"{done.files_deleted} file(s) of expired snapshots and {done.orphans_deleted} "
        f"unregistered file(s) deleted" + (f" ({done.skipped})" if done.skipped else "")
    )
    return 0


def _repair(args: argparse.Namespace) -> int:
    lake = open_lake(args.root)
    if args.filing_facts:
        if args.fundamentals or args.coverage_only:
            raise ValueError("--filing-facts cannot be combined with another repair")
        found = repair.filing_facts(lake, date.fromisoformat(args.filing_facts), print)
        for note in found.notes:
            print(note)
        print(f"{len(found.commits)} snapshot(s) written")
        return 1 if found.blocked else 0
    if args.fundamentals:
        if args.coverage_only:
            raise ValueError("--fundamentals cannot be combined with --coverage-only")
        commit = repair.fundamentals(lake)
        print(f"fundamentals v2: snapshot {commit.snapshot}" if commit else "nothing changed")
        return 0
    done = repair.daily_bars(lake, coverage_only=args.coverage_only)
    for symbol, rows in sorted(done.removed.items()):
        print(f"daily_bars: removed {rows:,} row(s) of {symbol} (not a security)")
    if done.kept is not None:
        print(f"daily_bars: {done.kept_rows:,} row(s) as they were kept in {done.kept}")
    if args.coverage_only:
        print(f"daily_bars: checked coverage against {done.checked_sessions} archived session(s)")
    else:
        print(
            f"daily_bars: divergence replayed over {done.reflagged_sessions} session(s) of archived "
            f"answers; flagged rows {done.flags_before:,} -> {done.flags_after:,}"
        )
    if done.missing:
        print(
            f"daily_bars: {sum(done.missing.values()):,} symbol-day gap(s) "
            f"in {len(done.missing):,} session(s), "
            f"{min(done.missing)} to {max(done.missing)}"
        )
    last = done.rebuilt[-1] if done.rebuilt else done.commit
    print(f"snapshot {last.snapshot}" if last else "nothing changed")
    return 0


def _upgrade(args: argparse.Namespace) -> int:
    root = lake_root(args.root)
    open_lake(root)  # refuse a directory that is not a lake
    pending = upgrade.owed(root)
    for migration in pending:
        print(f"owed: {migration.id}: {migration.title}")
    if not pending:
        print("the lake owes no migration")
        return 0
    if not args.apply:
        print("run `useq upgrade --apply` to hold and back up the lake, then migrate it")
        return 0
    done = upgrade.apply(root, __version__)
    if done["held"]:
        print(
            f"held {done['held']}, the lake as it was, in {upgrade.HOLDS}: "
            "retention keeps it until its entry is removed"
        )
    if done["backup"]:
        print(f"catalog copied to {done['backup']}")
    for step in done["migrations"]:
        if "error" in step:
            print(f"{step['id']}: failed: {step['error']}", file=sys.stderr)
        else:
            print(f"{step['id']}: {step['affected']:,} row(s) in {step['seconds']}s")
    return 0 if done["done"] else 1


def _schedule(args: argparse.Namespace) -> int:
    root = lake_root(args.root).resolve()
    at = time.fromisoformat(args.at)
    if args.action == "tick":
        # The timer's every-minute call: quiet unless today's update is due and unclaimed.
        day = schedule.claim(root, at)
        if day is None:
            return 0
        if jobs.direct():
            with daily_network.worker(day):
                return main(["--root", str(root), "sync"])
        # Queued, not run here: it takes its turn after any write already running,
        # and the executor that runs it outlives this tick.
        job = jobs.submit(
            root,
            ["sync"],
            priority=jobs.PRIORITY["daily"],
            requested_by="schedule",
            log=root / schedule.LOG,
        )
        print(f"queued today's update as job {job.job_id[:8]}")
        return 0
    if args.action == "check":
        open_lake(root).summary()  # every table's files, as this install reads them
        print(f"{root}: readable")
        return 0
    found = schedule.timer(root)
    if found.backend is None:
        print(f"useq: no system scheduler is known on this platform ({sys.platform})")
        return 1
    if args.action == "install":
        open_lake(root)  # refuse to schedule a directory that is not a lake
        pinned = schedule.pinned()
        if pinned.commit:
            print(f"installed usequity at commit {pinned.commit} for the schedule")
            if pinned.edits:
                print("  uncommitted changes in the checkout are not part of it")
        schedule.check_install(root, pinned.executable)
        found = schedule.install(root, at, pinned.executable)
        print(f"installed {found.name} ({found.kind}): sync daily from {at:%H:%M} New York")
        print(f"  runs   {' '.join(found.argv)}  (every minute)")
        print(f"  logs   {root / schedule.LOG}")
        return 0
    if args.action == "remove":
        removed = schedule.remove(root)
        print(f"removed {found.name}" if removed else "nothing was scheduled for this lake")
        return 0
    found = schedule.installed(root)
    if found is None:
        print("not scheduled: `useq schedule install` runs `sync` every day")
        return 1
    seen = found.observe()
    active = bool(seen["active"] and seen.get("owned"))
    shown = schedule.scheduled_at(found) or "?"
    state = "scheduled" if active else (seen["error"] or "defined but not active")
    print(f"{found.name} ({found.kind}): {state}, update daily from {shown} New York")
    print(f"  runs   {' '.join(found.argv)}")
    code = schedule.installed_versions(found)
    print("  code   " + ", ".join(f"{name} {version}" for name, version in code.items()))
    for run in health.runs(open_lake(root), last=3):
        recorded = run.get("code") or {}
        versions_used = ", ".join(f"{name} {recorded.get(name, 'unknown')}" for name in code)
        print(
            f"  ran    {run['started']}  {_outcome(run)}  {run['snapshots']} snapshot(s)  {versions_used}"
        )
    return 0 if active else 1


def _doctor(args: argparse.Namespace) -> int:
    found = doctor.checks(lake_root(args.root))
    for check in found:
        print(
            f"{check.state.upper() if check.state == 'fail' else check.state:<6}"
            f"{check.name:<12}{check.detail}"
        )
    failed = [check.name for check in found if check.state == "fail"]
    print(f"{len(failed)} check(s) failed: {', '.join(failed)}" if failed else "all checks passed")
    return 1 if failed else 0


def _outcome(run: dict) -> str:
    if run.get("job") == "check":
        return f"whole-lake check {run['status']}"
    if run["status"] == "interrupted":
        why = run.get("error") or "no end recorded"
        return f"INTERRUPTED ({why}; see logs/update.log)"
    if run["status"] == "running":
        return "running"
    if run.get("reason") == "xml_retry":
        state = "degraded" if run["status"] == "degraded" else run["status"]
        return f"{state} (historical XML retry)"
    return f"exit {run['exit']}" if run.get("exit") is not None else run["status"]


def _coverage_note(spec, cells) -> str:
    """One short phrase: how much of what a dataset owes it holds."""
    counts = cells.counts()
    if spec.coverage.by == "write":
        if counts["gap"]:
            return "refresh due"
        return f"current ({cells.cells['period'].max()})" if counts["covered"] else "-"
    owed = sum(counts[state] for state in ("covered", "empty", "gap", "lost"))
    note = f"{counts['covered']:,}/{owed:,} {spec.coverage.grain}s"
    if counts["lost"]:
        note += f"; {counts['lost']:,} lost"
    if counts["empty"]:
        note += f"; {counts['empty']:,} checked empty"
    if counts["gap"]:
        gaps = [cell.period for cell in cells.gaps()]
        shown = ", ".join(gaps[-3:])
        note += f"; missing {len(gaps):,} ({'..., ' if len(gaps) > 3 else ''}{shown})"
    return note


def _status(args: argparse.Namespace) -> int:
    lake = open_lake(args.root)
    found = health.coverage(lake)
    unsourced = access.unsourced(lake.root)
    pending = bar_coverage.pending(lake)
    current = lake.snapshot()
    print(f"{lake.root}  snapshot {current}")
    last = verify.saved(lake.root)
    if last:
        checked = last.get("snapshot")
        gap = verify.freshness(checked, current)["snapshot_gap"]
        state = "current" if gap == 0 else "stale"
        print(f"last check {last.get('at')}  snapshot {checked}  {state} (gap {gap})")
    print(f"{'dataset':<20}{'rows':>13}{'files':>7}  {'first':<12}{'last':<12}coverage")
    for item in lake.summary():
        spec = lake.registry[item.dataset]
        cells = found.datasets.get(item.dataset) if found is not None else None
        note = _coverage_note(spec, cells) if cells is not None else ""
        if cells is not None and item.dataset in unsourced:
            note = "no source (see `useq sources`)"
        if item.dataset == "daily_bars":
            watchlist = sorted(stored_sources(lake, "daily_bars") - set(BUILT_IN_VENDORS))
            if watchlist:
                note += f"; {', '.join(watchlist)} watchlist, under today's tickers"
        if item.dataset == "daily_bars" and pending:
            missing = sum(map(len, pending.values()))
            unverified = sum(not symbols for symbols in pending.values())
            if missing:
                note += f"; {missing:,} evidenced symbol-day gap(s)"
            if unverified:
                note += f"; {unverified:,} awaiting market discovery"
        print(
            f"{item.dataset:<20}{item.rows:>13,}{item.files:>7}  "
            f"{item.first or '-':<12}{item.last or '-':<12}{note}"
        )
    for note in health.loss_notes(lake):
        print(note)
    stale = derivations.pending(lake)
    if stale:
        print(f"pending rebuild: {', '.join(stale)} (run `useq sync`)")
    recent = health.runs(lake)
    if recent:
        print()
        print("recent updates")
        for run in recent:
            missing = f", missing {', '.join(run['missing'])}" if run["missing"] else ""
            if run.get("failed"):
                missing += f", FAILED: {', '.join(run['failed'])}"
            print(
                f"  {run['started']}  {_outcome(run)}  {run['snapshots']} snapshot(s), "
                f"{run['notes']} note(s){missing}"
            )
            for queue, counts in run.get("metadata", {}).get("insider_xml", {}).items():
                print(
                    f"    XML {queue}: {counts['requested']} requested, "
                    f"{counts['success']} succeeded, {counts['empty']} empty, "
                    f"{counts['failed']} failed, {counts['deferred']} deferred, "
                    f"{counts['remaining']} pending ({counts['delta']:+d})"
                )
    active = jobs.active(lake.root)
    if active:
        print()
        print("job queue")
        for job in active:
            command = " ".join(job.payload.get("argv") or [job.kind])
            print(
                f"  {job.job_id[:8]}  {job.state.value:<8} useq {command}  "
                f"(from {job.requested_by or 'unknown'}, {job.created_at})"
            )
    return 0


def _load(args: argparse.Namespace) -> int:
    frame = open_lake(args.root).load(
        args.dataset,
        start=args.start,
        end=args.end,
        columns=args.columns.split(",") if args.columns else None,
        snapshot=args.snapshot,
        symbols=args.symbols.split(",") if args.symbols else None,
        as_of=args.as_of,
        adjust=args.adjust,
    )
    return _show(frame, args.out)


def _query(args: argparse.Namespace) -> int:
    lake = open_lake(args.root)
    with sql.views(lake, args.snapshot) as found:
        try:
            frame = found.frame(args.sql)
        except duckdb.Error as exc:
            # DuckDB's own message names the line and the near miss; a dataset
            # stored under older columns at this snapshot has no view to find.
            notes = "".join(
                f"\n{name} has no view: {why}" for name, why in found.unreadable.items()
            )
            raise click.ClickException(f"{exc}{notes}") from exc
    return _show(frame, args.out)


def _verify(args: argparse.Namespace) -> int:
    found = verify.verify(
        open_lake(args.root),
        snapshot=args.snapshot,
        datasets=args.dataset.split(",") if args.dataset else None,
    )
    print(f"snapshot {found.snapshot}")
    print(f"{'dataset':<20}{'rows':>13}  digest")
    for table in found.tables:
        print(f"{table.dataset:<20}{table.rows:>13,}  {table.digest}")
    print()
    for check in found.checks:
        state = "FAIL" if check.state == "fail" else check.state
        print(f"{state:<6}{check.name:<20}{check.detail}")
    if found.breakdown and args.snapshot is None:
        print("Year and type breakdown in logs/verify.json under quality")
    failed = found.failed
    warnings = sum(check.state == "warn" for check in found.checks)
    if found.current_snapshot is not None and found.current_snapshot != found.snapshot:
        print(f"stale: current snapshot {found.current_snapshot}, checked {found.snapshot}")
        warnings += 1
    if failed:
        print(f"{len(failed)} check(s) failed: {', '.join(failed)}")
    elif warnings:
        print(f"no failures, {warnings} warning(s)")
    else:
        print("all checks passed")
    if args.snapshot is None and not args.dataset:
        verify.save(found, Path(open_lake(args.root).root))
    return 1 if failed else 0


def _serve(args: argparse.Namespace) -> int:
    from usequity import console

    console.serve(
        args.root, host=args.host, port=args.port, open_browser=args.open, docs_dir=args.docs_dir
    )
    return 0


_MCP_ADD_COMMANDS = ("claude-code", "codex")
_MCP_CONFIG_FILES = {
    "claude-desktop": "claude_desktop_config.json",
    "cursor": "~/.cursor/mcp.json",
    "gemini": "~/.gemini/settings.json",
    "windsurf": "~/.codeium/windsurf/mcp_config.json",
    "vscode": ".vscode/mcp.json",
}
MCP_CLIENTS = (*_MCP_ADD_COMMANDS, *_MCP_CONFIG_FILES)


def _useq_command() -> list[str]:
    """This installation's `useq` by absolute path: desktop clients do not inherit PATH."""
    import sys

    script = Path(sys.executable).with_name("useq.exe" if sys.platform == "win32" else "useq")
    return [str(script)] if script.is_file() else [sys.executable, "-m", "usequity"]


def _shell_quote(value: str) -> str:
    import shlex

    return shlex.quote(value)


def _print_mcp_config(client: str, root: Path) -> None:
    command = [*_useq_command(), "--root", str(root.resolve()), "mcp"]
    if client in _MCP_ADD_COMMANDS:
        click.echo("Run this in a terminal:", err=True)
        line = " ".join(_shell_quote(part) for part in command)
        click.echo(f"{client.split('-')[0]} mcp add usequity -- {line}")
        return
    server: dict[str, object] = {"command": command[0], "args": command[1:]}
    if client == "vscode":
        server = {"type": "stdio", **server}
    key = "servers" if client == "vscode" else "mcpServers"
    click.echo(f"Merge this into {_MCP_CONFIG_FILES[client]}, then restart the client:", err=True)
    click.echo(json.dumps({key: {"usequity": server}}, indent=2))


def _mcp(args: argparse.Namespace) -> int:
    from usequity import mcp

    root = lake_root(args.root)
    if args.client is not None:
        open_lake(root)
        _print_mcp_config(args.client, root)
        return 0
    open_lake(root)  # say "no lake" here, not in the agent's first tool call
    mcp.serve(root)
    return 0


def _quote(args: argparse.Namespace) -> int:
    """Realtime quotes, written to the terminal; nothing is stored."""
    from equitylake_core.realtime import RealtimeLimitError, RealtimeUnavailable, UnknownSymbol

    from usequity.realtime import Client

    wanted = list(args.symbols)
    if args.board and wanted:
        raise click.UsageError("give symbols or --board, not both")
    if not args.board and not wanted:
        raise click.UsageError("give at least one symbol, or --board")
    if args.interval is not None and (args.board or args.intraday):
        raise click.UsageError("--watch follows symbols, not a board or a minute line")
    if args.intraday and len(wanted) != 1:
        raise click.UsageError("--intraday takes exactly one symbol")
    try:
        client = Client(args.root if args.root else None)
        if args.interval is not None:
            for frame in client.watch(wanted, interval=args.interval, source=args.source) or ():
                _emit_quotes(frame, None, args.format)
            return 0
        if args.intraday:
            result = client.intraday_with_receipt(wanted[0], source=args.source)
            frame = result.frame.tail(args.top) if args.top else result.frame
        elif args.board:
            result = client.market_with_receipt(
                board=args.board,
                sort=args.sort or "pct_change",
                descending=not args.asc,
                top=args.top or QUOTE_BOARD_TOP,
                source=args.source,
            )
            frame = result.frame
        else:
            result = client.quote_with_receipt(wanted, source=args.source)
            frame = result.frame
            if args.sort:
                frame = frame.sort(args.sort, descending=not args.asc, nulls_last=True)
            if args.top:
                frame = frame.head(args.top)
    except UnknownSymbol as exc:
        hint = f"; did you mean: {', '.join(exc.candidates)}" if exc.candidates else ""
        raise click.ClickException(f"unknown symbol {exc.query}{hint}") from None
    except RealtimeLimitError as exc:
        raise click.UsageError(str(exc)) from None
    except RealtimeUnavailable as exc:
        raise click.ClickException(f"no source answered: {exc}") from None
    _emit_quotes(frame, result.receipt, args.format, intraday=args.intraday)
    return 0


#: Rows `useq quote --board` keeps unless --top says otherwise.
QUOTE_BOARD_TOP = 30
QUOTE_COLUMNS = (
    "symbol",
    "name",
    "last",
    "change",
    "pct_change",
    "open",
    "high",
    "low",
    "prev_close",
    "volume",
    "quote_time",
    "source",
)
INTRADAY_COLUMNS = ("minute", "price", "avg_price", "volume")


def _emit_quotes(frame, receipt, fmt: str, *, intraday: bool = False) -> None:

    import polars as pl

    if fmt == "json":
        payload = {"columns": frame.columns, "rows": frame.rows(), "origin": "realtime"}
        if receipt is not None:
            session = receipt.session
            payload["session"] = {
                "date": session.date,
                "state": session.state,
                "live": session.live,
            }
            payload["missing"] = dict(receipt.missing)
        click.echo(json.dumps(payload, default=str))
    elif fmt == "csv":
        click.echo(frame.write_csv(), nl=False)
    else:
        columns = INTRADAY_COLUMNS if intraday else QUOTE_COLUMNS
        shown = frame.select([name for name in columns if name in frame.columns])
        stamp = "minute" if intraday else "quote_time"
        if stamp in shown.columns:
            shown = shown.with_columns(pl.col(stamp).dt.strftime("%m-%d %H:%M:%S"))
        if receipt is not None:
            session = receipt.session
            line = f"session {session.date.isoformat()}: {session.state.replace('_', ' ')}"
            click.echo(line + ("" if session.live else " (these prices are not moving now)"))
        with pl.Config(
            tbl_rows=max(shown.height, 1),
            tbl_cols=len(shown.columns),
            tbl_hide_dataframe_shape=True,
            tbl_hide_column_data_types=True,
            thousands_separator=",",
            float_precision=2,
            tbl_width_chars=200,
        ):
            click.echo(str(shown))
    if receipt is not None:
        for symbol, reason in receipt.missing.items():
            click.echo(f"no quote for {symbol}: {reason}", err=True)


def _snapshot_create(args: argparse.Namespace) -> int:
    lake = open_lake(args.root)
    datasets = list(args.dataset)
    frozen = research.freeze(
        lake,
        args.out,
        datasets,
        snapshot=args.snapshot,
    )
    print(f"snapshot {frozen.snapshot}: {frozen.path}")
    return 0


def _snapshot_replay(args: argparse.Namespace) -> int:
    found = research.replay(args.source)
    for frame, receipt in found:
        print(f"{receipt.dataset}  snapshot {receipt.snapshot}  {frame.height:,} rows")
    return 0


def _sec_export(args: argparse.Namespace) -> int:
    manifest = sec_snapshot.export(
        open_lake(args.root), Path(args.target), progress=lambda line: print(line, flush=True)
    )
    size = sum(f["bytes"] for d in manifest["datasets"].values() for f in d["files"])
    print(
        f"snapshot {manifest['snapshot']}, filings through {manifest['indexed_through']}: "
        f"{size / 1e6:,.0f} MB in {args.target}"
    )
    return 0


def _sec_import(args: argparse.Namespace) -> int:
    done = sec_snapshot.import_copy(
        open_lake(args.root), args.source, progress=lambda line: print(line, flush=True)
    )
    rows = ", ".join(f"{name} {count:,}" for name, count in done.rows.items())
    print(f"{rows}; filings through {done.indexed}")
    print("`useq sync` goes on from there a day at a time")
    return 0


def _show(frame, out_path: str | None) -> int:
    """Print *frame*, or write it to *out_path* (``.parquet`` or ``.csv``)."""
    if out_path is None:
        print(frame)
        return 0
    out = Path(out_path)
    if out.suffix == ".csv":
        frame.write_csv(out)
    elif out.suffix == ".parquet":
        frame.write_parquet(out)
    else:
        raise ValueError(f"--out must end in .parquet or .csv, not {out.suffix!r}")
    print(f"{frame.height:,} rows -> {out}")
    return 0


class UsequityGroup(core_cli.MarketGroup):
    """The `useq` group: the core skeleton with this market's failures."""

    sections = (
        ("Start here", ("demo", "init", "config", "doctor", "upgrade")),
        ("Run the pipeline", ("sync", "schedule", "repair", "sec", "clean", "mark-lost")),
        ("Check the lake", ("status", "check", "sources", "readiness")),
        ("Use the lake", ("load", "query", "quote", "serve", "mcp", "snapshot")),
    )
    logger = logging.getLogger("usequity.cli")
    # Click prints every failure itself; without logging configured, Python's
    # last-resort handler would print the record a second time.
    logger.addHandler(logging.NullHandler())
    #: Failures that are the lake's state or the caller's input, printed without a traceback.
    expected = (CatalogError, ValueError, schedule.ScheduleError, schedule.InstallError)


def _call(handler: str, ctx: click.Context, **options: object) -> int:
    """Run the handler named *handler* (looked up now, so tests can replace it)."""
    args = argparse.Namespace(root=ctx.obj["root"], **options)
    return globals()[handler](args)


#: The arguments `useq` was started with, for the queue to name and hand on a command.
_ARGV: ContextVar[tuple[str, ...]] = ContextVar("usequity_argv", default=())


def _command_argv(ctx: click.Context) -> list[str]:
    """This command and its arguments as typed, without group options and ``--detach``."""
    path = ctx.command_path.split()[1:]
    typed = list(_ARGV.get())
    start = 0
    for name in path:
        start = typed.index(name, start) + 1 if name in typed[start:] else start
    return [*path, *(part for part in typed[start:] if part != "--detach")]


def _queued(handler: str, ctx: click.Context, priority: str, **options: object) -> int:
    """Run *handler* as this lake's job: after conflicting work, or by the executor (``--detach``)."""
    detach = bool(options.pop("detach", False))
    root = lake_root(ctx.obj["root"]).resolve()
    open_lake(root)  # refuse a directory that is not a lake before queueing in it
    argv = _command_argv(ctx)
    rank = jobs.PRIORITY[priority]
    if detach and not jobs.direct():
        return jobs.detach(root, argv, priority=rank)
    with jobs.turn(root, argv, priority=rank):
        return jobs.finish(root, _call(handler, ctx, **options))


def _detach_option(command):
    return click.option(
        "--detach",
        is_flag=True,
        help="hand the command to the lake's executor and return at once",
    )(command)


@click.group("useq", cls=UsequityGroup, context_settings=core_cli.CONTEXT_SETTINGS, help=__doc__)
@click.version_option(__version__, message="%(prog)s %(version)s")
@click.option("--root", help="the lake directory (default: $USEQUITY_ROOT, else ~/usequity)")
@click.pass_context
def cli(ctx: click.Context, root: str | None) -> None:
    ctx.obj = {"root": root}


@cli.command("init", help="make an empty lake")
@click.pass_context
def init_command(ctx: click.Context, **options: object) -> int:
    return _call("_init", ctx, **options)


@cli.command("demo", help="build the zero-key sample lake and run the delisting-bias showcase")
@click.option(
    "--dir",
    "dir",
    help="directory for the sample lake (default: --root if set, else ./sample-lake)",
)
@click.option("--serve", is_flag=True, help="start the read-only web console on the sample lake")
@click.option("--open", "open", is_flag=True, help="start the web console and open it in a browser")
@click.option("--host", default="127.0.0.1", help="address to listen on (default: 127.0.0.1)")
@click.option("--port", type=int, default=8765, help="port to listen on (default: 8765)")
@click.pass_context
def demo_command(ctx: click.Context, **options: object) -> int:
    return _call("_demo", ctx, **options)


_CATCH_UP = ("since", "identity", "actions", "sec_fill")
_WINDOW = ("end", "uncovered", "official_closes", "replace")


def _sync_options(command):
    """The options of `sync`: catching up (no ``--start``), or a window of past sessions."""
    options = [
        click.option(
            "--since",
            help="look for sessions without bars from this date (default: 10 days back)",
        ),
        click.option(
            "--identity",
            is_flag=True,
            help="rebuild security identity now instead of once a week (a few minutes)",
        ),
        click.option(
            "--actions",
            is_flag=True,
            help="fetch splits and dividends and recompute adjustment factors",
        ),
        click.option(
            "--sec-fill",
            is_flag=True,
            help="refill issuers, filings and facts from SEC's bulk files (about 3 GB, 15 minutes)",
        ),
        click.option(
            "--start",
            help="fill daily bars of past sessions from this date, a month at a time "
            "(bars exist from 2016)",
        ),
        click.option("--end", help="last date of the window, YYYY-MM-DD (default: today)"),
        click.option(
            "--uncovered",
            is_flag=True,
            help="in the window, fetch tickers no identity interval covers on sessions with bars",
        ),
        click.option(
            "--official-closes",
            is_flag=True,
            help="in the window, fetch the official close of every session that has bars and "
            "none yet (a month per snapshot; can stop and run again)",
        ),
        click.option(
            "--replace",
            is_flag=True,
            help="replace the table from the new source, covering every stored session",
        ),
        _detach_option,
        click.pass_context,
    ]
    for option in reversed(options):
        command = option(command)
    return command


def _sync(ctx: click.Context, options: dict) -> int:
    """Catch every dataset up, or (``--start``) fill a window of past sessions."""
    detach = options.pop("detach", False)
    if options.get("start"):
        given = [name for name in _CATCH_UP if options.get(name)]
        if given:
            raise click.UsageError(
                f"--{given[0].replace('_', '-')} catches up and cannot be used with --start"
            )
        chosen = [name for name in ("uncovered", "official_closes", "replace") if options[name]]
        if len(chosen) > 1:
            flags = " and ".join("--" + name.replace("_", "-") for name in chosen)
            raise click.UsageError(f"{flags} cannot be used together")
        window = {name: options[name] for name in ("start", *_WINDOW)}
        return _queued("_backfill", ctx, "window", detach=detach, **window)
    given = [name for name in _WINDOW if options.get(name)]
    if given:
        raise click.UsageError(f"--{given[0].replace('_', '-')} needs --start")
    catch_up = {name: options[name] for name in _CATCH_UP}
    return _queued("_update", ctx, "daily", detach=detach, **catch_up)


@cli.command("sync", help="bring every dataset up to date; --start fills past sessions")
@_sync_options
def sync_command(ctx: click.Context, **options: object) -> int:
    return _sync(ctx, options)


def _renamed(old: str, new: str) -> None:
    print(
        f"useq: `{old}` is now `{new}`; the old name goes in the next release",
        file=sys.stderr,
    )


@cli.command("update", hidden=True, help="renamed: `useq sync`")
@_sync_options
def update_command(ctx: click.Context, **options: object) -> int:
    _renamed("useq update", "useq sync")
    return _sync(ctx, options)


@cli.command("backfill", hidden=True, help="renamed: `useq sync --start`")
@_sync_options
def backfill_command(ctx: click.Context, **options: object) -> int:
    _renamed("useq backfill", "useq sync --start")
    if not options.get("start"):
        raise click.UsageError("Missing option '--start'.")
    return _sync(ctx, options)


@cli.command(
    "mark-lost",
    help="record that a dataset's owed cells can no longer be had, so they are not asked again",
)
@click.argument("dataset", type=click.Choice(lost.fillable(REGISTRY)))
@click.option("--start", required=True, help="first date, YYYY-MM-DD")
@click.option("--end", help="last date, YYYY-MM-DD (default: --start)")
@click.option("--reason", help="why the data can no longer be had (required to mark)")
@click.option("--withdraw", is_flag=True, help="owe the lost cells in the window again")
@click.option("--apply", is_flag=True, help="write it (without: show what would be marked)")
@click.pass_context
def mark_lost_command(ctx: click.Context, **options: object) -> int:
    if not options["apply"]:
        return _call("_mark_lost", ctx, **options)
    return _queued("_mark_lost", ctx, "upkeep", **options)


@cli.command("status", help="what each dataset holds")
@click.pass_context
def status_command(ctx: click.Context) -> int:
    return _call("_status", ctx)


@cli.command(
    "clean", help="expire old snapshots and delete the files only they used (update does this)"
)
@click.option("--keep", type=int, default=retention.KEEP, help="revisions kept of each dataset")
@click.option(
    "--keep-days",
    type=int,
    default=retention.KEEP_DAYS,
    help="how long a revision is kept after it stops being current",
)
@click.option("--dry-run", is_flag=True)
@click.pass_context
def clean_command(ctx: click.Context, **options: object) -> int:
    if options["dry_run"]:
        return _call("_clean", ctx, **options)
    return _queued("_clean", ctx, "upkeep", **options)


@cli.command("repair", help="apply today's rules to stored rows")
@click.option("--fundamentals", is_flag=True, help="rebuild all SEC vintages in acceptance order")
@click.option("--coverage-only", is_flag=True, help="record gaps from archived market responses")
@click.option(
    "--filing-facts",
    metavar="SINCE",
    help="read reports filed from this date on whose facts SEC's companyfacts left out",
)
@_detach_option
@click.pass_context
def repair_command(ctx: click.Context, **options: object) -> int:
    return _queued("_repair", ctx, "upkeep", **options)


@cli.command("upgrade", help="list the format migrations the lake owes; --apply runs them")
@click.option("--apply", is_flag=True, help="hold and back up the lake, then migrate it")
@click.pass_context
def upgrade_command(ctx: click.Context, **options: object) -> int:
    if not options["apply"]:
        return _call("_upgrade", ctx, **options)
    return _queued("_upgrade", ctx, "upkeep", **options)


@cli.group("readiness", help="measure source availability without changing sync")
def readiness_group() -> None:
    pass


@readiness_group.command("plan", help="list four weeks of probe slots without contacting sources")
@click.option("--start", required=True, help="first New York date, YYYY-MM-DD")
def readiness_plan_command(start: str) -> None:
    plan = [
        {"day": day.day.isoformat(), "slot": slot.isoformat()}
        for day, slot in probes.slots(date.fromisoformat(start))
    ]
    click.echo(json.dumps(plan, indent=2))


@readiness_group.command("probe", help="ask configured sources once if a planned slot is due")
@click.option("--start", required=True, help="fixed first date of the four-week plan, YYYY-MM-DD")
@click.option("--journal", required=True, type=click.Path(dir_okay=False, path_type=Path))
@click.pass_context
def readiness_probe_command(ctx: click.Context, start: str, journal: Path) -> None:
    found = probes.tick(lake_root(ctx.obj["root"]), journal, date.fromisoformat(start))
    click.echo(json.dumps(found))


@readiness_group.command(
    "report", help="compare publication and probe times and replay a trial clock"
)
@click.option("--journal", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option(
    "--trial", default="05:30", show_default=True, help="hypothetical New York ask, HH:MM"
)
@click.pass_context
def readiness_report_command(ctx: click.Context, journal: Path | None, trial: str) -> None:
    samples = probes.observations(journal) if journal else []
    report = readiness.report(open_lake(ctx.obj["root"]), samples, time.fromisoformat(trial))
    click.echo(json.dumps(report, indent=2))


@cli.command("schedule", help="run `sync` every day")
@click.argument("action", type=click.Choice(["install", "status", "remove", "check", "tick"]))
@click.option("--at", default="06:30", help="New York time to run at, HH:MM (default: 06:30)")
@click.pass_context
def schedule_command(ctx: click.Context, **options: object) -> int:
    return _call("_schedule", ctx, **options)


@cli.command("doctor", help="check this install and the lake: versions, settings, format, schedule")
@click.pass_context
def doctor_command(ctx: click.Context) -> int:
    return _call("_doctor", ctx)


@cli.command("sources", help="which vendor fills which role for each dataset, and what is missing")
@click.pass_context
def sources_command(ctx: click.Context) -> int:
    return _call("_sources", ctx)


@cli.command(
    "config",
    help="where the lake, its settings and the credentials are, and which sources are used",
)
@click.pass_context
def config_command(ctx: click.Context) -> int:
    return _call("_config", ctx)


@cli.command("load", help="print or export a dataset's rows")
@click.argument("dataset", type=click.Choice(REGISTRY.names()))
@click.option("--start", help="first date, YYYY-MM-DD")
@click.option("--end", help="last date, YYYY-MM-DD")
@click.option("--columns", help="comma-separated column names")
@click.option(
    "--symbols", help="comma-separated tickers; each names a security through all its tickers"
)
@click.option(
    "--as-of",
    help="a date or timestamp with offset for availability (unsupported for macro_indicators)",
)
@click.option(
    "--adjust",
    type=click.Choice(ADJUST_MODES),
    help="add adjusted daily bar prices: split (qfq), backward (hfq), or total_return",
)
@click.option("--snapshot", type=int, help="read the lake as it was at this snapshot")
@click.option("--out", help="write to this .parquet or .csv file instead of printing")
@click.pass_context
def load_command(ctx: click.Context, **options: object) -> int:
    return _call("_load", ctx, **options)


@cli.command("query", help="run read-only SQL; each dataset is a view of its stored rows")
@click.argument("sql")
@click.option("--snapshot", type=int, help="read the lake as it was at this snapshot")
@click.option("--out", help="write to this .parquet or .csv file instead of printing")
@click.pass_context
def query_command(ctx: click.Context, **options: object) -> int:
    return _call("_query", ctx, **options)


@cli.command("serve", help="a read-only web console for the lake, on this machine")
@click.option(
    "--docs-dir",
    type=click.Path(exists=True, file_okay=False, path_type=Path),
    help="also serve the built documentation directory under /docs/",
)
@click.option("--host", default="127.0.0.1", help="address to listen on (default: 127.0.0.1)")
@click.option("--port", type=int, default=8765, help="port to listen on (default: 8765)")
@click.option("--open", "open", is_flag=True, help="open the console in a browser")
@click.pass_context
def serve_command(ctx: click.Context, **options: object) -> int:
    return _call("_serve", ctx, **options)


@cli.command("mcp", help="serve the lake to an AI agent as read-only MCP tools, over stdio")
@click.option(
    "--print-config",
    "client",
    type=click.Choice(MCP_CLIENTS),
    default=None,
    help="print what to paste into this MCP client, with absolute paths filled in, and exit",
)
@click.pass_context
def mcp_command(ctx: click.Context, **options: object) -> int:
    return _call("_mcp", ctx, **options)


@cli.command(
    "quote",
    help="current prices from Alpaca, asked now and never stored; the lake adds names, "
    "previous closes and market values",
)
@click.argument("symbols", nargs=-1)
@click.option(
    "--board",
    type=click.Choice(["all", "nasdaq", "nyse", "amex", "etf"]),
    help="quote a whole board instead of symbols, ranked by --sort (needs a lake)",
)
@click.option("--sort", help="sort by this column, largest first (default pct_change with --board)")
@click.option("--asc", is_flag=True, help="sort smallest first")
@click.option("--top", type=click.IntRange(min=1), help="keep the first N rows (30 with --board)")
@click.option("--intraday", is_flag=True, help="one symbol's minute line for the session")
@click.option(
    "--watch",
    "interval",
    type=float,
    metavar="SECONDS",
    help="ask again every SECONDS (3 at least), printing the rows that moved, until the close",
)
@click.option(
    "--format",
    type=click.Choice(["table", "csv", "json"]),
    default="table",
    show_default=True,
    help="csv and json carry every column",
)
@click.option(
    "--source",
    type=click.Choice(["auto", "alpaca", "alpaca_delayed"]),
    default="auto",
    show_default=True,
    help="alpaca: IEX, live; alpaca_delayed: the full tape, 15 minutes behind",
)
@click.pass_context
def quote_command(ctx: click.Context, **options: object) -> int:
    return _call("_quote", ctx, **options)


def _check_options(command):
    command = click.option(
        "--dataset", help="comma-separated datasets to check (default: all, with invariants)"
    )(command)
    command = click.option(
        "--snapshot", type=int, help="check the lake as it was at this snapshot"
    )(command)
    return click.pass_context(command)


@cli.command(
    "check",
    help="check stored rows: keys, rules, digests, the invariants between datasets, coverage",
)
@_check_options
def check_command(ctx: click.Context, **options: object) -> int:
    return _call("_verify", ctx, **options)


@cli.command("verify", hidden=True, help="renamed: `useq check`")
@_check_options
def verify_command(ctx: click.Context, **options: object) -> int:
    _renamed("useq verify", "useq check")
    return _call("_verify", ctx, **options)


@cli.group("snapshot", help="freeze datasets and receipts so the same read can be made again")
def snapshot_group() -> None:
    pass


@snapshot_group.command(
    "create", help="copy the lake at one snapshot, with a receipt for each dataset"
)
@click.option(
    "--dataset",
    "dataset",
    multiple=True,
    required=True,
    type=click.Choice(REGISTRY.names()),
    help="dataset to cite (repeatable)",
)
@click.option("--out", required=True, help="folder to write the research snapshot to")
@click.option("--snapshot", type=int, help="freeze this snapshot (default: the latest)")
@click.pass_context
def snapshot_create_command(ctx: click.Context, **options: object) -> int:
    return _call("_snapshot_create", ctx, **options)


@snapshot_group.command(
    "replay", help="reread a research snapshot; the same receipt must return the same rows"
)
@click.argument("source")
@click.pass_context
def snapshot_replay_command(ctx: click.Context, **options: object) -> int:
    return _call("_snapshot_replay", ctx, **options)


@cli.group("sec", help="a prebuilt copy of the SEC datasets, instead of SEC's 3 GB first fill")
def sec_group() -> None:
    pass


@sec_group.command("export", help="write this lake's SEC datasets and a manifest to a folder")
@click.argument("target")
@click.pass_context
def sec_export_command(ctx: click.Context, **options: object) -> int:
    return _call("_sec_export", ctx, **options)


@sec_group.command("verify", help="check the manifest and every partition without writing a lake")
@click.argument("source")
def sec_verify_command(source: str) -> int:
    manifest = sec_snapshot.verify_copy(source)
    for name in sec_snapshot.DATASETS:
        item = manifest["datasets"][name]
        print(f"{name}: {item['rows']:,} rows, {len(item['files'])} files")
    print(f"SEC copy verified through {manifest['indexed_through']}")
    return 0


@sec_group.command(
    "import", help="fill a lake with no SEC data from a copy: a folder, or the URL of one"
)
@click.argument("source")
@click.pass_context
def sec_import_command(ctx: click.Context, **options: object) -> int:
    return _queued("_sec_import", ctx, "upkeep", **options)


def _write_utf8() -> None:
    """Let a piped or redirected table through where the default encoding cannot hold it.

    Windows gives a pipe the legacy code page, which has no box-drawing characters.
    """
    for stream in (sys.stdout, sys.stderr):
        if not stream.isatty() and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")


def main(argv: Sequence[str] | None = None) -> int:
    """Run `useq` on *argv* (default: the process's arguments); the exit code."""
    _write_utf8()
    token = _ARGV.set(tuple(sys.argv[1:] if argv is None else argv))
    extra = {}
    if argv is None:
        invoked = Path(sys.argv[0]).name.removesuffix(".exe")
        if invoked in {"useq", "usequity"}:
            extra["prog_name"] = invoked
    try:
        return core_cli.run(cli, argv, **extra)
    finally:
        _ARGV.reset(token)


if __name__ == "__main__":
    raise SystemExit(main())
