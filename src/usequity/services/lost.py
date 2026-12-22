"""Record that owed cells can no longer be had, or withdraw that record.

A source that drops days for good (an endpoint that closed, an archive a
vendor no longer serves) leaves cells the planner would ask about forever. A
person decides they are lost; the decision goes into the lake's answer ledger
(the core's ``_attempts``) as ``lost``, its reason in the ``note``, so the
planner stops asking, ``status`` and ``check`` show the loss and why, and
rows that arrive later still cover the cell. The rule is CNEquity's
(``cne repair mark-lost``), on the core's ledger.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import polars as pl
from equitylake_core import coverage as cov
from equitylake_core.lake import Lake
from equitylake_core.lock import lake_lock
from equitylake_core.plan import Scope, plan

from usequity.health import final_session
from usequity.market import EASTERN, LakeCalendar

__all__ = ["LostCells", "fillable", "mark_lost"]

#: Cells listed in a result; the count is always whole.
SAMPLE = 20


def fillable(registry) -> list[str]:
    """The datasets filled cell by cell, the only ones whose cells can be lost."""
    return [
        name
        for name in registry.names()
        if (spec := registry[name]).coverage is not None and spec.coverage.by != "write"
    ]


@dataclass(frozen=True)
class LostCells:
    """What :func:`mark_lost` found, and whether it wrote it."""

    action: str
    dataset: str
    start: date
    end: date
    reason: str | None
    #: The planner's state of every cell in the window (for ``mark_lost``).
    states: dict[str, int] = field(default_factory=dict)
    #: The cells marked (or withdrawn), by period then entity.
    cells: list[tuple[str, str]] = field(default_factory=list)
    run: str | None = None
    snapshot: int | None = None

    @property
    def applied(self) -> bool:
        return self.run is not None


def mark_lost(
    lake: Lake,
    dataset: str,
    start: date,
    end: date,
    *,
    reason: str | None,
    apply: bool = False,
    withdraw: bool = False,
    now: datetime | None = None,
) -> LostCells:
    """Mark *dataset*'s owed cells in [*start*, *end*] lost, or (*withdraw*) owed again.

    Only datasets filled cell by cell qualify, and only cells the planner
    calls ``gap`` are marked: a covered, empty or
    not-yet-due cell is not a loss. Withdrawing takes the cells whose latest
    answer is ``lost`` and clears the exclusion. A complete answer without
    rows is a gap. Use partial for volume (its downloader keys on
    complete sessions) and for price sessions with existing rows. A partial month would mask later file imports.
    Nothing is written without *apply*.
    """
    spec = lake.registry[dataset]
    if spec.coverage is None:
        raise ValueError(f"{dataset} declares no coverage, so it owes no cells")
    if spec.coverage.by == "write":
        # Any answer counts as a fresh read of a refreshed table; a loss means nothing there.
        raise ValueError(f"{dataset} is refreshed whole, not filled by day; nothing can be lost")
    if end < start:
        raise ValueError(f"--end {end} is before --start {start}")
    reason = (reason or "").strip() or None
    if not withdraw and reason is None:
        raise ValueError("say why the cells are lost (--reason)")
    moment = now or datetime.now(UTC)
    states: dict[str, int] = {}
    if withdraw:
        with lake.catalog() as catalog:
            found = cov.attempted(catalog, dataset)
        gone = cov.lost(found) if found.height else found
        cells = sorted(
            (period, entity)
            for period, entity in gone.select("period", "entity").iter_rows()
            if _overlaps(spec.coverage.grain, period, start, end)
        )
        states = {"lost": len(cells)}
    else:
        # Core uses the scope end as its publication cutoff. A request for
        # one old day must still include the month/quarter end plus its lag.
        grain = spec.coverage.grain
        cutoff = moment.astimezone(EASTERN).date() - timedelta(days=1)
        if grain == "session":
            cutoff = final_session(lake, moment) or date.min
        last = cov.span(grain, cov.label(grain, end))[1] + spec.coverage.lag
        through = max(end, min(cutoff, last))
        planned = (
            plan(
                lake,
                Scope(start, through, datasets=(dataset,)),
                now=moment,
                calendar=LakeCalendar(lake),
            )
            .datasets[dataset]
            .cells.filter(pl.col("period") <= cov.label(grain, end))
        )
        if end > cutoff:
            future = [
                p for p in planned["period"] if cov.span(grain, p)[1] + spec.coverage.lag > cutoff
            ]
            planned = planned.with_columns(
                state=pl.when(pl.col("period").is_in(future) & (pl.col("state") == "gap"))
                .then(pl.lit("not_due"))
                .otherwise(pl.col("state"))
            )
        states = {
            str(state): int(n)
            for state, n in planned.group_by("state").len().sort("state").iter_rows()
        }
        cells = sorted(
            planned.filter(pl.col("state") == "gap").select("period", "entity").iter_rows()
        )
    action = "withdraw" if withdraw else "mark_lost"
    found = LostCells(action, dataset, start, end, reason, states, cells)
    if not apply or not cells:
        return found
    run = f"mark-lost-{uuid4().hex[:12]}" + (":withdraw" if withdraw else "")
    reopen = {period for period, _ in cells} if dataset == "short_volume" else set()
    if withdraw and dataset in ("daily_bars", "official_closes"):
        stored = Lake.load(lake, dataset, start=start, end=end, columns=["trade_date"])
        reopen = {day.isoformat() for day in stored["trade_date"].unique()}
    rows = pl.DataFrame(
        {
            "dataset": [dataset] * len(cells),
            "period": [period for period, _ in cells],
            "entity": [entity for _, entity in cells],
            "run": [run] * len(cells),
            "asked_at": [moment] * len(cells),
            "outcome": [
                ("partial" if period in reopen else "complete") if withdraw else "lost"
                for period, _ in cells
            ],
            "note": [reason] * len(cells),
        },
        schema_overrides={"asked_at": pl.Datetime("us", "UTC")},
    )
    with lake_lock(lake.root), lake.catalog(read_only=False) as catalog:
        snapshot = cov.record(catalog, rows, message=f"useq {action} {dataset}")
    return LostCells(action, dataset, start, end, reason, states, cells, run, snapshot)


def _overlaps(grain, period: str, start: date, end: date) -> bool:
    first, last = cov.span(grain, period)
    return first <= end and last >= start
