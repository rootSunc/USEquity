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

import polars as pl
from equitylake_core.lake import Commit, Lake
from equitylake_core.raw import RawArchive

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


def daily_bars(lake: Lake) -> Repair:
    found = Repair()
    bars = Lake.load(lake, "daily_bars")
    if bars.is_empty():
        return found
    kept = bars.filter(pl.col("symbol").map_elements(plain, return_dtype=pl.Boolean))
    gone = bars.filter(~pl.col("symbol").map_elements(plain, return_dtype=pl.Boolean))
    found.removed = dict(gone.group_by("symbol").len().iter_rows())
    found.flags_before = kept.filter(pl.col("flags").list.contains(DIVERGENCE)).height
    archive = RawArchive(lake.root / "raw")
    answers: dict[str, dict] = {}
    for entry in archive.entries(massive.NAME):
        if entry["key"].startswith("grouped/") and entry["status"] == 200:
            answers[entry["key"].split("/", 1)[1]] = entry  # the latest answer for the day wins
    references = []
    for day, entry in answers.items():
        rows = massive.parse_grouped(archive.body(massive.NAME, entry))
        references.append(rows.with_columns(date=pl.lit(day).str.to_date()))
    if references:
        reference = pl.concat(references).unique(["date", "symbol"], keep="last")
        replay = (pl.col("source") == alpaca.NAME) & pl.col("date").is_in(
            reference["date"].unique()
        )
        joined = kept.join(reference, on=["date", "symbol"], how="left", suffix="_reference")
        recomputed = flags_against(joined, reference)
        others = pl.col("flags").list.set_difference(pl.lit([DIVERGENCE]))
        kept = joined.with_columns(
            flags=pl.when(replay).then(others.list.concat(recomputed)).otherwise(pl.col("flags"))
        ).select(bars.columns)
        found.reflagged_sessions = reference["date"].n_unique()
    found.flags_after = kept.filter(pl.col("flags").list.contains(DIVERGENCE)).height
    with lake.write("repair-daily-bars") as write:
        write.replace("daily_bars", kept)
        found.commit = write.commit(message="daily_bars: today's rules on stored rows")
    return found
