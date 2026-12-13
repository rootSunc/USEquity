"""Rebuild securities and their attributes, then record that the weekly refresh ran."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

import polars as pl
from equitylake_core.lake import Commit, Lake
from equitylake_core.source import Fetcher

from usequity.datasets import securities
from usequity.datasets.securities import breaks, ciks
from usequity.health import refreshed_label
from usequity.roles import Assignment, sources_for
from usequity.sources import alpaca, openfigi


def refresh(
    lake: Lake,
    fetcher: Fetcher,
    moment: datetime,
    roles: list[Assignment],
    notes: list[str] | None = None,
    progress: Callable[[str], None] = lambda _line: None,
) -> Commit | None:
    """Replace ``securities``, ``security_attributes`` and ``security_aliases`` from the
    reference list."""
    stored = (
        Lake.load(lake, securities.ALIASES.name)
        if lake.revisions(securities.ALIASES.name)
        else None
    )
    found, history, aliases = securities.fetch(
        fetcher,
        moment.date(),
        Lake.load(lake, "security_attributes"),
        renames=alpaca.NAME in sources_for(roles, "securities"),
        traded=lambda symbols: securities.traded_in(lake, symbols),
        figis=openfigi.NAME in sources_for(roles, "securities"),
        known=Lake.load(lake, "securities"),
        listed=securities.first_bars(lake),
        aliases=stored,
        refine=_refiner(lake, progress),
        progress=progress,
        notes=notes,
    )
    with lake.write(f"identity-{moment:%Y%m%d}") as write:
        write.replace("securities", found)
        write.replace("security_attributes", history)
        write.replace(securities.ALIASES.name, aliases)
        # Recorded even when nothing changed: the weekly rebuild was done.
        write.empty("securities", [refreshed_label(moment.date())])
        write.empty("security_attributes", [refreshed_label(moment.date())])
        write.empty(securities.ALIASES.name, [refreshed_label(moment.date())])
        return write.commit(message=f"identity {moment.date()}")


def _refiner(
    lake: Lake, progress: Callable[[str], None]
) -> Callable[[pl.DataFrame, pl.DataFrame], tuple[pl.DataFrame, pl.DataFrame]]:
    """Check CIKs against SEC, then cut the breaks, with what the lake stores."""
    has = {name for name in ("issuers", "filings", "daily_bars", "corporate_actions")
           if lake.revisions(name)}  # fmt: skip

    def refine(found: pl.DataFrame, history: pl.DataFrame) -> tuple[pl.DataFrame, pl.DataFrame]:
        if {"issuers", "filings"} <= has:
            filers = set(
                Lake.load(
                    lake,
                    "filings",
                    columns=["cik", "form"],
                    where=pl.col("form").is_in(list(ciks.ISSUER_FORMS)),
                )["cik"].unique()
            )
            found, checked = ciks.check(found, Lake.load(lake, "issuers"), filers)
            progress(
                "cik check: "
                + ", ".join(f"{name} {checked[name]:,}" for name in ciks.CHECKS if name in checked)
            )
        if {"filings", "daily_bars"} <= has:
            common = found.filter(pl.col("asset_type") == "CS")["security_id"].implode()
            symbols = history.filter(pl.col("security_id").is_in(common))["symbol"].unique()
            bars = Lake.load(
                lake,
                "daily_bars",
                columns=["symbol", "trade_date", "close"],
                where=pl.col("symbol").is_in(symbols.to_list()),
            )
            actions = (
                Lake.load(
                    lake,
                    "corporate_actions",
                    where=pl.col("action_type").is_in(["split", "reverse_split"]),
                )
                if "corporate_actions" in has
                else pl.DataFrame()
            )
            candidates = breaks.jumps(bars, actions)
            filings = Lake.load(
                lake,
                "filings",
                columns=["cik", "form", "filed", "items"],
                where=((pl.col("form") == "8-K") & pl.col("items").str.contains("1.03"))
                | pl.col("form").str.starts_with("8-A12")
                | pl.col("form").is_in(list(breaks.REPORTS)),
            )
            found_breaks = breaks.find(history, found, candidates, filings)
            history, found = breaks.cut(history, found, found_breaks)
            explained = int(candidates["explained"].sum()) if candidates.height else 0
            progress(
                f"breaks: {candidates.height:,} closes over {breaks.JUMP:g}x the day before, "
                f"{explained:,} explained by splits, {found_breaks.height:,} cut "
                + str(dict(found_breaks.group_by("reason").len().iter_rows()))
            )
        return found, history

    return refine
