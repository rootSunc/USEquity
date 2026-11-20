"""``usequity``: make a lake, keep it up to date, look at what it holds."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from equitylake_core.catalog import CatalogError

from usequity import REGISTRY, USLake, __version__, lake_root, open_lake
from usequity.sources import massive
from usequity.update import backfill, fetcher_for, update


def _init(args: argparse.Namespace) -> int:
    lake = USLake.init(lake_root(args.root), REGISTRY)
    print(f"lake ready at {lake.root}")
    return 0


def _update(args: argparse.Namespace) -> int:
    lake = open_lake(args.root)
    since = date.fromisoformat(args.since) if args.since else None
    fetcher = fetcher_for(lake)
    if args.actions and (fetcher is None or massive.NAME not in fetcher.policies):
        raise ValueError("corporate actions need Massive: see configs/sources.example.toml")
    report = update(
        lake,
        since=since,
        fetcher=fetcher,
        identity=True if args.identity else False if args.actions else None,
        actions=args.actions,
        progress=lambda line: print(line, flush=True),
    )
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
    if fetcher is None:
        raise ValueError("no source is configured: see configs/sources.example.toml")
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


def _status(args: argparse.Namespace) -> int:
    lake = open_lake(args.root)
    print(f"{lake.root}  snapshot {lake.snapshot()}")
    print(f"{'dataset':<24}{'rows':>12}{'files':>7}  {'first':<12}{'last':<12}")
    for item in lake.summary():
        print(
            f"{item.dataset:<24}{item.rows:>12,}{item.files:>7}  "
            f"{item.first or '-':<12}{item.last or '-':<12}"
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
    top.add_argument(
        "--root", help="the lake directory (default: $USEQUITY_ROOT, else data/us-lake)"
    )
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
    except (CatalogError, ValueError) as exc:
        print(f"usequity: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
