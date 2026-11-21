"""``usequity``: make a lake, keep it up to date, look at what it holds."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from datetime import UTC, date, datetime, time
from pathlib import Path

from equitylake_core.catalog import CatalogError

from usequity import (
    REGISTRY,
    USLake,
    __version__,
    config,
    health,
    lake_root,
    open_lake,
    schedule,
)
from usequity.market import VENDORS
from usequity.roles import primary
from usequity.update import backfill, fetcher_for, update


def _init(args: argparse.Namespace) -> int:
    lake = USLake.init(lake_root(args.root), REGISTRY)
    config.write_lake_template(lake.root)
    print(f"lake ready at {lake.root}")
    return 0


def _config(args: argparse.Namespace) -> int:
    root = lake_root(args.root)
    lake_file = root / config.LAKE_FILE
    credentials = config.credentials_path()
    print(f"lake         {root}" + ("" if root.is_dir() else "  (not made yet)"))
    print(f"settings     {lake_file}" + ("" if lake_file.is_file() else "  (none)"))
    print(f"credentials  {credentials}" + ("" if credentials.is_file() else "  (none)"))
    for state in config.source_states(root):
        print(f"source       {state.name}: {'used' if state.used else 'not used'}, {state.reason}")
    if config.LEGACY_SOURCES.is_file():
        print(
            f"note         {config.LEGACY_SOURCES} is no longer read; move its keys to {credentials}"
        )
    return 0


def _sources(args: argparse.Namespace) -> int:
    root = lake_root(args.root)
    print("vendors")
    for state in config.source_states(root):
        info = VENDORS[state.name]
        terms = ("official" if info.official else "unofficial") + (
            ", may be passed on" if info.redistributable else ", not to be passed on"
        )
        print(f"  {info.name:<9} {'usable' if state.used else 'not usable':<11} {state.reason}")
        print(f"  {'':<9} {info.title}; {terms}; free plan: {info.limits}")
    print()
    print("roles")
    for item in config.assignments(root):
        filled = item.source or "-"
        print(f"  {item.dataset:<18} {item.use.role:<11} {filled:<9} {item.use.gives}")
        if item.source is None:
            print(f"  {'':<18} {'':<11} {'':<9} without it: {item.use.without} ({item.reason})")
    return 0


def _update(args: argparse.Namespace) -> int:
    lake = open_lake(args.root)
    started = datetime.now(UTC)
    print(f"usequity update {started:%Y-%m-%d %H:%M:%S} UTC", flush=True)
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
            ),
        )


def _run_update(lake, args: argparse.Namespace):
    since = date.fromisoformat(args.since) if args.since else None
    fetcher = fetcher_for(lake)
    roles = config.assignments(lake.root)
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
    if report.missing:
        print("still missing: " + ", ".join(day.isoformat() for day in report.missing))
        return 2
    if not report.commits:
        print("up to date")
    return 0


def _backfill(args: argparse.Namespace) -> int:
    lake = open_lake(args.root)
    fetcher = fetcher_for(lake)
    if fetcher is None or primary(config.assignments(lake.root), "daily_bars") is None:
        raise ValueError("no source can fill daily_bars: see `usequity sources`")
    report = backfill(
        lake,
        fetcher,
        date.fromisoformat(args.start),
        date.fromisoformat(args.end) if args.end else None,
        uncovered=args.uncovered,
        progress=lambda line: print(line, flush=True),
    )
    for note in report.notes:
        print(note)
    rows = sum(commit.rows.get("daily_bars", 0) for commit in report.commits)
    print(f"{len(report.commits)} month(s) written, {rows:,} rows in them")
    if report.missing:
        print(f"{len(report.missing)} session(s) still without bars")
        return 2
    return 0


def _schedule(args: argparse.Namespace) -> int:
    root = lake_root(args.root)
    if args.action == "install":
        open_lake(root)  # refuse to schedule a directory that is not a lake
        at = time.fromisoformat(args.at)
        job = schedule.install(root, at)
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
    for run in health.runs(open_lake(root), last=3):
        print(f"  ran    {run['started']}  exit {run['exit']}  {run['snapshots']} snapshot(s)")
    return 0 if loaded else 1


def _coverage_note(spec, cells) -> str:
    """One short phrase: how much of what a dataset owes it holds."""
    counts = cells.counts()
    if spec.coverage.by == "write":
        if counts["gap"]:
            return "refresh due"
        return f"current ({cells.cells['period'].max()})" if counts["covered"] else "-"
    owed = sum(counts[state] for state in ("covered", "empty", "gap"))
    note = f"{counts['covered']:,}/{owed:,} {spec.coverage.grain}s"
    if counts["gap"]:
        gaps = [cell.period for cell in cells.gaps()]
        shown = ", ".join(gaps[-3:])
        note += f"; missing {len(gaps):,} ({'..., ' if len(gaps) > 3 else ''}{shown})"
    return note


def _status(args: argparse.Namespace) -> int:
    lake = open_lake(args.root)
    found = health.coverage(lake)
    print(f"{lake.root}  snapshot {lake.snapshot()}")
    print(f"{'dataset':<20}{'rows':>13}{'files':>7}  {'first':<12}{'last':<12}coverage")
    for item in lake.summary():
        spec = lake.registry[item.dataset]
        cells = found.datasets.get(item.dataset) if found is not None else None
        note = _coverage_note(spec, cells) if cells is not None else ""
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
            print(
                f"  {run['started']}  exit {run['exit']}  {run['snapshots']} snapshot(s), "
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
        **({"symbols": args.symbols.split(","), "as_of": args.as_of} if args.symbols else {}),
        **({"adjust": args.adjust} if args.adjust else {}),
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
    commands.add_parser("init", help="make an empty lake").set_defaults(run=_init)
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
    fill.add_argument(
        "--uncovered",
        action="store_true",
        help="on sessions that already have bars, fetch tickers no identity interval covers",
    )
    fill.set_defaults(run=_backfill)
    commands.add_parser("status", help="what each dataset holds").set_defaults(run=_status)
    planned = commands.add_parser("schedule", help="run `update` every day (macOS, Linux)")
    planned.add_argument("action", choices=["install", "status", "remove"])
    planned.add_argument(
        "--at", default="06:30", help="New York time to run at, HH:MM (default: 06:30)"
    )
    planned.set_defaults(run=_schedule)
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
    load.add_argument("--as-of", help="the day the --symbols tickers are meant on (default: now)")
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
    except (CatalogError, ValueError, schedule.ScheduleError) as exc:
        print(f"usequity: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
