"""Recompute ``market_breadth`` when what it is derived from changed."""

from __future__ import annotations

import polars as pl
from equitylake_core.lake import Lake
from equitylake_core.lock import lake_lock

from usequity.datasets import market_breadth
from usequity.health import Report
from usequity.steps import derivations


def _present(lake: Lake, name: str, schema: dict[str, pl.DataType]) -> pl.DataFrame:
    with lake.catalog() as catalog:
        present = catalog.has_table(name)
    if not present:
        return pl.DataFrame(schema=schema)
    return Lake.load(lake, name, columns=list(schema)).cast(schema)


def compute(lake: Lake) -> pl.DataFrame:
    """``market_breadth`` from what the lake stores now."""
    return market_breadth.derive(
        _present(
            lake, "daily_bars", {"trade_date": pl.Date, "symbol": pl.String, "close": pl.Float64}
        ),
        _present(lake, "returns", {"trade_date": pl.Date, "symbol": pl.String, "ret": pl.Float64}),
        _present(lake, "securities", {"security_id": pl.String, "asset_type": pl.String}),
        _present(
            lake,
            "security_attributes",
            {
                "symbol": pl.String,
                "security_id": pl.String,
                "start_date": pl.Date,
                "end_date": pl.Date,
                "line": pl.String,
            },
        ),
    )


def rederive(lake: Lake, report: Report) -> None:
    """Recompute when the rule or an input changed since the last build."""
    with lake_lock(lake.root):
        if not derivations.due(lake, "market_breadth"):
            return
        frame = compute(lake)
        with lake.write("market-breadth") as write:
            if write.replace("market_breadth", frame) != frame.height:
                raise ValueError("market_breadth: derived rows were rejected")
            derivations.built(write, "market_breadth")
            commit = write.commit(message="market breadth")
    if commit is not None:
        report.commits.append(commit)
    report.notes.append(f"market breadth: {frame.height:,} sessions derived")
