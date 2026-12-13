"""Applying today's rules to rows stored under yesterday's.

A parser or rule fix changes what new rows look like; the rows already
stored keep the old answer until something applies the fix to them. For
``daily_bars`` that is:

* symbols the lake no longer accepts (exchange test issues) are removed;
* ``cross_source_divergence`` is recomputed for every session whose
  second-source answer (Massive's grouped bars) is in the raw archive, so
  the check is replayed over what Massive said then, not asked again.

Rows of other sessions keep their flags. The table is replaced in one
snapshot, and only if something changed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import polars as pl
from equitylake_core.lake import Commit, Lake
from equitylake_core.lock import lake_lock
from equitylake_core.raw import RawArchive

from usequity.datasets.daily_bars import coverage
from usequity.datasets.daily_bars.massive import parse_grouped
from usequity.datasets.daily_bars.source import DIVERGENCE, flags_against
from usequity.sources import alpaca, massive
from usequity.symbols import plain


@dataclass
class Repair:
    commit: Commit | None = None
    removed: dict[str, int] = field(default_factory=dict)
    reflagged_sessions: int = 0
    flags_before: int = 0
    flags_after: int = 0
    missing: dict[date, int] = field(default_factory=dict)
    checked_sessions: int = 0


def daily_bars(lake: Lake, *, coverage_only: bool = False) -> Repair:
    with lake_lock(lake.root):
        return _repair(lake, coverage_only)


def _repair(lake: Lake, coverage_only: bool) -> Repair:
    found = Repair()
    archive = RawArchive(lake.root)
    answers: dict[date, dict] = {}
    for entry in archive.entries(massive.NAME):
        if entry["key"].startswith("grouped/") and entry["status"] == 200:
            answers[date.fromisoformat(entry["key"].split("/", 1)[1])] = entry
    if coverage_only:
        if not answers:
            return found
        bars = Lake.load(
            lake,
            "daily_bars",
            start=min(answers),
            end=max(answers),
            columns=["trade_date", "symbol", "source"],
        )
    else:
        bars = Lake.load(lake, "daily_bars")
    if bars.is_empty():
        return found
    allowed = pl.col("symbol").map_elements(plain, return_dtype=pl.Boolean)
    kept = bars.filter(allowed)
    if not coverage_only:
        found.removed = dict(bars.filter(~allowed).group_by("symbol").len().iter_rows())
        found.flags_before = kept.filter(pl.col("flags").list.contains(DIVERGENCE)).height
    references = []
    for day, entry in answers.items():
        rows = parse_grouped(archive.body(massive.NAME, entry))
        references.append(rows.with_columns(trade_date=pl.lit(day)))
    changes: dict[date, set[str] | None] = {}
    prior = coverage.pending(lake)
    if references:
        reference = pl.concat(references).unique(["trade_date", "symbol"], keep="last")
        dates = reference["trade_date"].unique().to_list()
        replay = (pl.col("source") == alpaca.NAME) & pl.col("trade_date").is_in(dates)
        stored = coverage.symbols_by_day(kept.filter(replay).select("trade_date", "symbol"))
        expected = coverage.symbols_by_day(
            reference.filter(pl.col("symbol").map_elements(plain, return_dtype=pl.Boolean))
        )
        days = expected.keys() & stored.keys()
        found.checked_sessions = len(days)
        for day in sorted(days):
            missing = (expected[day] | {s for s in prior.get(day, ()) if plain(s)}) - stored[day]
            changes[day] = missing or None
            if missing:
                found.missing[day] = len(missing)
        if not coverage_only:
            joined = kept.join(
                reference,
                on=["trade_date", "symbol"],
                how="left",
                suffix="_reference",
                maintain_order="left",
            )
            recomputed = flags_against()
            others = pl.col("flags").list.set_difference(pl.lit([DIVERGENCE]))
            kept = joined.with_columns(
                flags=pl.when(replay)
                .then(others.list.concat(recomputed))
                .otherwise(pl.col("flags"))
            ).select(bars.columns)
            found.reflagged_sessions = reference["trade_date"].n_unique()
    if not coverage_only:
        found.flags_after = kept.filter(pl.col("flags").list.contains(DIVERGENCE)).height
    with lake.write("repair-daily-bars") as write:
        if not coverage_only and (
            found.removed or not kept["flags"].equals(bars["flags"], null_equal=True)
        ):
            write.replace("daily_bars", kept)
        for day, missing in changes.items():
            coverage.record(write, day, prior.get(day), missing)
        found.commit = write.commit(message="daily_bars: today's rules on stored rows")
    return found
