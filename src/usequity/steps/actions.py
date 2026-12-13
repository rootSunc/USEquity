"""Refresh corporate actions and recompute adjustment factors when their inputs change."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime

import polars as pl
from equitylake_core.coverage import attempted
from equitylake_core.lake import Lake
from equitylake_core.lock import lake_lock
from equitylake_core.source import Fetcher, FetchError

from usequity.datasets import adj_factors, corporate_actions
from usequity.datasets.official_closes.prices import closes
from usequity.health import Report, refreshed_label, refreshed_on
from usequity.roles import Assignment, sources_for
from usequity.sources import alpaca

FACTOR_INPUTS = {"corporate_actions", "daily_bars", "official_closes", "security_attributes"}
FACTORS_COMPUTED = "computed"


def rederive(lake: Lake, report: Report) -> None:
    """Recompute when inputs changed, including after an interrupted update or backfill."""
    with lake_lock(lake.root):
        revisions = {row["dataset"]: row["committed_at"] for row in lake.revisions()}
        if "corporate_actions" not in revisions:
            return
        latest_input = max(revisions[name] for name in FACTOR_INPUTS & revisions.keys())
        with lake.catalog() as catalog:
            checks = attempted(catalog, "adj_factors")
        checked = checks.filter(
            (pl.col("period") == FACTORS_COMPUTED) & (pl.col("outcome") == "complete")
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
        history = Lake.load(lake, "security_attributes")
        factors = adj_factors.derive(actions, closes(lake, actions, history), history)
        with lake.write("adjustment-factors") as write:
            write.replace("adj_factors", factors)
            write.complete("adj_factors", [FACTORS_COMPUTED])
            commit = write.commit(message="adj_factors")
    if commit is not None:
        report.commits.append(commit)


def refresh(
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

    Alpaca is asked from 2016 once, when the stored actions hold none of its
    reverse splits or mergers (a lake from before they were taken), and from
    the same day as Massive after that.
    """
    history = Lake.load(lake, "security_attributes")
    stored = Lake.load(lake, "corporate_actions")
    since = None
    last = refreshed_on(lake, "corporate_actions")
    if stored.height and last is not None:
        since = min(last, date.today()) - corporate_actions.OVERLAP
    asks_alpaca = alpaca.NAME in sources_for(roles, "corporate_actions")
    alpaca_since = since
    if since is not None and asks_alpaca and not _has_alpaca_actions(stored):
        alpaca_since = corporate_actions.ALPACA_FLOOR
    try:
        fresh = corporate_actions.fetch(
            fetcher,
            history,
            since=since,
            alpaca_since=alpaca_since,
            alpaca_actions=asks_alpaca,
            progress=progress,
        )
    except FetchError as exc:
        report.failures.append(f"corporate actions: not refreshed ({exc})")
        return
    with lake_lock(lake.root):
        if since is None:
            actions = fresh
        else:
            actions = corporate_actions.merge(
                Lake.load(lake, "corporate_actions"), fresh, since, alpaca_since
            )
        history = Lake.load(lake, "security_attributes")
        factors = adj_factors.derive(actions, closes(lake, actions, history), history)
        with lake.write(f"actions-{date.today():%Y%m%d}") as write:
            write.replace("corporate_actions", actions)
            write.empty("corporate_actions", [refreshed_label(date.today())])
            write.replace("adj_factors", factors)
            write.complete("adj_factors", [FACTORS_COMPUTED])
            commit = write.commit(message="corporate actions")
    if commit is not None:
        report.commits.append(commit)
    progress(f"corporate actions: {actions.height:,} events, {factors.height:,} factor rows")
    checked = corporate_actions.checks(actions)
    if checked:
        progress(
            "split checks: " + ", ".join(f"{name} {count:,}" for name, count in checked.items())
        )


def _has_alpaca_actions(stored: pl.DataFrame) -> bool:
    """Whether *stored* holds an Alpaca reverse split or merger; older lakes hold neither."""
    if stored.is_empty() or "source" not in stored.columns:
        return False
    return (
        stored.filter(
            (pl.col("source") == alpaca.NAME)
            & pl.col("action_type").is_in(["reverse_split", *corporate_actions.MERGERS])
        ).height
        > 0
    )
