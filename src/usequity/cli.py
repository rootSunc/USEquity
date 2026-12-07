"""``usequity``: make a lake, keep it up to date, look at what it holds."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from datetime import UTC, date, datetime, time
from pathlib import Path

from equitylake_core.catalog import CatalogError
from equitylake_core.lock import LockTimeout, lake_lock
from equitylake_core.records import LakeMigrationRequired

from usequity import (
    REGISTRY,
    USLake,
    __version__,
    access,
    config,
    doctor,
    health,
    lake_root,
    open_lake,
    repair,
    retention,
    schedule,
    upgrade,
    versions,
)
from usequity.datasets.daily_bars import coverage as bar_coverage
from usequity.market import VENDORS
from usequity.roles import primary
from usequity.steps.run import (
    Report,
    backfill,
    fetch_official_closes,
    fetcher_for,
    replace_sources,
    stored_sources,
    update,
)

#: Where a demo lake goes when no root is named, apart from a real one.
DEMO_ROOT = "~/usequity-demo"


def _init(args: argparse.Namespace) -> int:
    demo = args.profile == "demo"
    root = lake_root(args.root or (DEMO_ROOT if demo else None))
    lake = USLake.init(root, REGISTRY)
    config.write_lake_template(lake.root, demo=demo)
    print(f"lake ready at {lake.root}")
    if not demo:
        return 0
    print(
        "filling the demo: a few tickers from Yahoo, and their SEC filings if SEC_USER_AGENT is set"
    )
    args.root = str(lake.root)
    for flag in ("since", "identity", "actions", "sec_fill"):
        setattr(args, flag, None)
    code = _update(args)
    print(
        f"""
try it:
  usequity --root {lake.root} status
  usequity --root {lake.root} load daily_bars --symbols AAPL --start 2026-01-01 --adjust split
  usequity --root {lake.root} load fundamentals --symbols NVDA --columns item,period_end,days,value

  from usequity import open_lake
  lake = open_lake("{lake.root}")
  lake.load("fundamentals", symbols=["AAPL"], as_of="2024-03-01")

The whole market since 2016 needs a free Alpaca key: see `usequity config`."""
    )
    return code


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
    for state in access.source_states(root):
        info = VENDORS[state.name]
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
    run_id = health.start_run(lake, started, code_versions)
    print(
        f"usequity update {started:%Y-%m-%d %H:%M:%S} UTC "
        f"(usequity {code_versions['usequity']}, core {code_versions['equitylake-core']})",
        flush=True,
    )
    report = None
    code = 1
    try:
        report = _run_update(lake, args)
        code = _print_report(report)
        return code
    finally:
        health.record_run(
            lake,
            health.Run(
                started=started,
                finished=datetime.now(UTC),
                exit=code,
                snapshots=len(report.commits) if report else 0,
                missing=[day.isoformat() for day in report.missing] if report else [],
                notes=len(report.notes) if report else 0,
                failed=[f.split(":", 1)[0] for f in report.failures] if report else ["update"],
            ),
            run_id,
        )


def _run_update(lake, args: argparse.Namespace):
    since = date.fromisoformat(args.since) if args.since else None
    fetcher = fetcher_for(lake)
    roles = access.assignments(lake.root)
    if args.actions and primary(roles, "corporate_actions") is None:
        raise ValueError("no source can fill corporate_actions: see `usequity sources`")
    return update(
        lake,
        since=since,
        fetcher=fetcher,
        roles=roles,
        identity=True if args.identity else None,
        actions=True if args.actions else None,
        fill_sec=True if args.sec_fill else None,
        progress=lambda line: print(line, flush=True),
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
        raise ValueError("no source can fill daily_bars: see `usequity sources`")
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
        raise ValueError("backfill by month needs Alpaca; a watchlist lake fills with `update`")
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


def _clean(args: argparse.Namespace) -> int:
    lake = open_lake(args.root)
    done = retention.apply(lake, keep_days=args.keep_days, dry_run=args.dry_run)
    print(
        f"{done.snapshots} snapshot(s): keep {done.kept}, expire {done.expired}; "
        f"{done.files_deleted} file(s) of expired snapshots and {done.orphans_deleted} "
        f"unregistered file(s) deleted" + (f" ({done.skipped})" if done.skipped else "")
    )
    return 0


def _repair(args: argparse.Namespace) -> int:
    lake = open_lake(args.root)
    done = repair.daily_bars(lake, coverage_only=args.coverage_only)
    for symbol, rows in sorted(done.removed.items()):
        print(f"daily_bars: removed {rows:,} row(s) of {symbol} (not a security)")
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
    print(f"snapshot {done.commit.snapshot}" if done.commit else "nothing changed")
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
        print("run `usequity upgrade --apply` to hold and back up the lake, then migrate it")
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
    root = lake_root(args.root)
    if not schedule.supported():
        print(schedule.unsupported(root))
        return 0 if args.action == "remove" else 1
    if args.action == "install":
        open_lake(root)  # refuse to schedule a directory that is not a lake
        at = time.fromisoformat(args.at)
        pinned = schedule.pin()
        if pinned.commit:
            print(f"installed usequity at commit {pinned.commit} for the schedule")
            if pinned.edits:
                print("  uncommitted changes in the checkout are not part of it")
        job = schedule.install(root, at, pinned.executable)
        print(f"installed {job.label}: daily at {job.at}")
        print(f"  runs   {' '.join(job.command)}")
        print(f"  logs   {root.resolve() / schedule.LOG}")
        print(f"  file   {job.path}")
        return 0
    if args.action == "remove":
        job = schedule.remove(root)
        print(f"removed {job.label}" if job else "nothing was scheduled for this lake")
        return 0
    job, loaded = schedule.installed(root)
    if not job.path.exists():
        print("not scheduled: `usequity schedule install` runs `update` every day")
        return 1
    print(f"{job.label}: {'scheduled' if loaded else 'defined but not loaded'}, daily at {job.at}")
    print(f"  file   {job.path}")
    ran = schedule.scheduled_command(job)
    if ran:
        print(f"  runs   {' '.join(ran)}")
        print(f"  code   usequity {schedule.installed_from(ran[0]) or 'unknown'}")
    for run in health.runs(open_lake(root), last=3):
        print(f"  ran    {run['started']}  {_outcome(run)}  {run['snapshots']} snapshot(s)")
    return 0 if loaded else 1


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
    if run.get("state") == "interrupted":
        return "INTERRUPTED (no end recorded; see logs/update.log)"
    if run.get("state") == "running":
        return f"running (pid {run.get('pid')})"
    return f"exit {run['exit']}"


def _coverage_note(spec, cells) -> str:
    """One short phrase: how much of what a dataset owes it holds."""
    counts = cells.counts()
    if spec.coverage.by == "write":
        if counts["gap"]:
            return "refresh due"
        return f"current ({cells.cells['period'].max()})" if counts["covered"] else "-"
    owed = sum(counts[state] for state in ("covered", "empty", "gap"))
    note = f"{counts['covered']:,}/{owed:,} {spec.coverage.grain}s"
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
    roles = access.assignments(lake.root)
    filled = {item.dataset for item in roles if item.use.role == "primary" and item.source}
    fed = {"symbol_history": "securities", "issuers": "filings"}
    pending = bar_coverage.pending(lake)
    print(f"{lake.root}  snapshot {lake.snapshot()}")
    print(f"{'dataset':<20}{'rows':>13}{'files':>7}  {'first':<12}{'last':<12}coverage")
    for item in lake.summary():
        spec = lake.registry[item.dataset]
        cells = found.datasets.get(item.dataset) if found is not None else None
        note = _coverage_note(spec, cells) if cells is not None else ""
        role = fed.get(item.dataset, item.dataset)
        if cells is not None and any(r.dataset == role for r in roles) and role not in filled:
            note = "no source (see `usequity sources`)"
        if item.dataset == "daily_bars" and "yahoo" in stored_sources(lake, "daily_bars"):
            note += "; Yahoo watchlist, under today's tickers"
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
    if args.out is None:
        print(frame)
        return 0
    out = Path(args.out)
    if out.suffix == ".csv":
        frame.write_csv(out)
    elif out.suffix == ".parquet":
        frame.write_parquet(out)
    else:
        raise ValueError(f"--out must end in .parquet or .csv, not {out.suffix!r}")
    print(f"{frame.height:,} rows -> {out}")
    return 0


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="usequity", description=__doc__)
    top.add_argument("--version", action="version", version=f"usequity {__version__}")
    top.add_argument("--root", help="the lake directory (default: $USEQUITY_ROOT, else ~/usequity)")
    commands = top.add_subparsers(dest="command", required=True)
    made = commands.add_parser("init", help="make an empty lake")
    made.add_argument(
        "--profile",
        choices=["empty", "demo"],
        default="empty",
        help="demo: no keys, ten tickers from Yahoo and their SEC data, filled right away "
        f"(default root {DEMO_ROOT})",
    )
    made.set_defaults(run=_init)
    refresh = commands.add_parser("update", help="bring every dataset up to date")
    refresh.add_argument(
        "--since", help="look for sessions without bars from this date (default: 10 days back)"
    )
    refresh.add_argument(
        "--identity",
        action="store_true",
        help="rebuild security identity now instead of once a week (a few minutes)",
    )
    refresh.add_argument(
        "--actions",
        action="store_true",
        help="fetch splits and dividends and recompute adjustment factors",
    )
    refresh.add_argument(
        "--sec-fill",
        action="store_true",
        help="refill issuers, filings and facts from SEC's bulk files (about 3 GB, 15 minutes)",
    )
    refresh.set_defaults(run=_update)
    fill = commands.add_parser(
        "backfill", help="fetch daily bars of past sessions, a month at a time"
    )
    fill.add_argument(
        "--start", required=True, help="first date, YYYY-MM-DD (bars exist from 2016)"
    )
    fill.add_argument("--end", help="last date, YYYY-MM-DD (default: today)")
    mode = fill.add_mutually_exclusive_group()
    mode.add_argument(
        "--uncovered",
        action="store_true",
        help="on sessions that already have bars, fetch tickers no identity interval covers",
    )
    mode.add_argument(
        "--official-closes",
        action="store_true",
        help="fetch the official close of every session from --start that has bars and none yet "
        "(a month per snapshot; can stop and run again)",
    )
    mode.add_argument(
        "--replace",
        action="store_true",
        help="stage the new source for the requested dates, then publish the replacement together",
    )
    fill.set_defaults(run=_backfill)
    commands.add_parser("status", help="what each dataset holds").set_defaults(run=_status)
    cleaning = commands.add_parser(
        "clean", help="expire old snapshots and delete the files only they used (update does this)"
    )
    cleaning.add_argument("--keep-days", type=int, default=retention.KEEP_DAYS)
    cleaning.add_argument("--dry-run", action="store_true")
    cleaning.set_defaults(run=_clean)
    repairing = commands.add_parser(
        "repair", help="apply today's rules to stored rows (test issues, divergence flags)"
    )
    repairing.add_argument(
        "--coverage-only", action="store_true", help="record gaps from archived market responses"
    )
    repairing.set_defaults(run=_repair)
    upgrading = commands.add_parser(
        "upgrade", help="list the format migrations the lake owes; --apply runs them"
    )
    upgrading.add_argument(
        "--apply", action="store_true", help="hold and back up the lake, then migrate it"
    )
    upgrading.set_defaults(run=_upgrade)
    planned = commands.add_parser("schedule", help="run `update` every day (macOS, Linux)")
    planned.add_argument("action", choices=["install", "status", "remove"])
    planned.add_argument(
        "--at", default="06:30", help="New York time to run at, HH:MM (default: 06:30)"
    )
    planned.set_defaults(run=_schedule)
    commands.add_parser(
        "doctor", help="check this install and the lake: versions, settings, format, schedule"
    ).set_defaults(run=_doctor)
    commands.add_parser(
        "sources", help="which vendor fills which role for each dataset, and what is missing"
    ).set_defaults(run=_sources)
    commands.add_parser(
        "config",
        help="where the lake, its settings and the credentials are, and which sources are used",
    ).set_defaults(run=_config)
    load = commands.add_parser("load", help="print or export a dataset's rows")
    load.add_argument("dataset", choices=REGISTRY.names())
    load.add_argument("--start", help="first date, YYYY-MM-DD")
    load.add_argument("--end", help="last date, YYYY-MM-DD")
    load.add_argument("--columns", help="comma-separated column names")
    load.add_argument(
        "--symbols", help="comma-separated tickers; each names a security through all its tickers"
    )
    load.add_argument(
        "--as-of", help="a YYYY-MM-DD date or a timestamp with offset for exact SEC availability"
    )
    load.add_argument(
        "--adjust", choices=["split", "total_return"], help="restate daily bar prices"
    )
    load.add_argument("--snapshot", type=int, help="read the lake as it was at this snapshot")
    load.add_argument("--out", help="write to this .parquet or .csv file instead of printing")
    load.set_defaults(run=_load)
    return top


def main(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        return args.run(args)
    except (
        CatalogError,
        LakeMigrationRequired,
        LockTimeout,
        ValueError,
        schedule.ScheduleError,
    ) as exc:
        print(f"usequity: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
