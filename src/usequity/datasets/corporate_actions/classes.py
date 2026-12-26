"""Migration: name the action classes and split the adjustment factors.

Stored ``split`` rows that remove shares become ``reverse_split``; ``dividend``
rows become ``cash_dividend`` with ``kind`` ``regular`` or ``special``.
``adj_factors`` trades ``split_factor`` for ``price_factor`` and
``share_factor`` (a spin-off moves the price factor now, not the dividend
factor), so the table is made again from the relabelled actions. Alpaca's
reverse splits, mergers and the split checks are not here: the next refresh
asks Alpaca for them from 2016.
"""

from __future__ import annotations

from dataclasses import replace

import polars as pl
from equitylake_core.lake import Lake
from equitylake_core.read import load as read

from usequity.datasets import adj_factors
from usequity.datasets.corporate_actions.source import (
    dividend_kind,
    number,
    share_action,
)
from usequity.datasets.corporate_actions.spec import SPEC
from usequity.datasets.official_closes.prices import factors as derive_factors

MIGRATION = "corporate-actions-classes"


def owes_classes(lake: Lake) -> bool:
    """Whether stored actions use the old names or ``adj_factors`` the old columns."""
    with lake.catalog() as catalog:
        if not catalog.has_table(SPEC.name):
            return False
        # Before the shared column names the column was ``action``.
        stored = catalog.column_types(SPEC.name)
        action = "action_type" if "action_type" in stored else "action"
        old = catalog.execute(
            f"SELECT count(*) FROM {SPEC.name} WHERE {action} IN ('split', 'dividend') "
            f"AND ({action} = 'dividend' OR split_to < split_from)"
        ).fetchone()
        factors = (
            catalog.column_types(adj_factors.SPEC.name)
            if catalog.has_table(adj_factors.SPEC.name)
            else {}
        )
    return bool(old and old[0]) or "split_factor" in factors


def before_rewrite(actions: pl.DataFrame) -> pl.DataFrame:
    """Earlier migrations also write through today's action rules.

    Leave modern rows (including their sequence numbers) untouched. The
    separate factor migration can still be due when the old columns remain.
    """
    legacy = (pl.col("action_type") == "dividend") | (
        (pl.col("action_type") == "split") & (pl.col("split_to") < pl.col("split_from"))
    )
    return relabel(actions) if actions.select(legacy.any()).item() else actions


def relabel(actions: pl.DataFrame) -> pl.DataFrame:
    """*actions* under the new class names, numbered again."""
    is_split = pl.col("action_type") == "split"
    named = share_action(pl.col("split_from"), pl.col("split_to"))
    return number(
        actions.drop("seq").with_columns(
            pl.when(pl.col("action_type") == "dividend")
            .then(dividend_kind(pl.col("kind")))
            .when(is_split & (pl.col("kind") == "split"))
            .then(named)
            .otherwise(pl.col("kind"))
            .alias("kind"),
            pl.when(pl.col("action_type") == "dividend")
            .then(pl.lit("cash_dividend"))
            .when(is_split)
            .then(named)
            .otherwise(pl.col("action_type"))
            .alias("action_type"),
        )
    )


def migrate(lake: Lake, *, apply: bool) -> dict[str, int]:
    """Relabel the stored actions and make ``adj_factors`` again from them."""
    with lake.catalog() as catalog:
        stored = set(catalog.column_types(SPEC.name))
        old = replace(
            SPEC, columns={k: v for k, v in SPEC.columns.items() if k in stored}, rules=()
        )
        actions = read(catalog, old)
        before = (
            catalog.execute(f"SELECT count(*) FROM {adj_factors.SPEC.name}").fetchone()[0]
            if catalog.has_table(adj_factors.SPEC.name)
            else 0
        )
    relabelled = relabel(actions)
    history = Lake.load(lake, "security_attributes")
    factors = derive_factors(lake, relabelled, history)
    report = {
        "affected": relabelled.height,
        "reverse_splits": relabelled.filter(pl.col("action_type") == "reverse_split").height,
        "factor_rows_before": before,
        "factor_rows_after": factors.height,
    }
    for kind, count in (
        relabelled.filter(pl.col("action_type") == "cash_dividend").group_by("kind").len().rows()
    ):
        report[f"cash_dividend:{kind}"] = count
    if apply:
        with lake.write(MIGRATION) as write:
            if write.replace(SPEC.name, relabelled) != relabelled.height:
                raise ValueError("corporate_actions: relabelled actions were rejected")
            write.rebuild(adj_factors.SPEC.name)
            if write.replace(adj_factors.SPEC.name, factors) != factors.height:
                raise ValueError("adj_factors: factors were rejected")
            write.commit(message="action classes; price and share factors")
    return report
