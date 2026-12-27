"""Columns renamed to the names both markets use (``equitylake_core.concepts``).

The lake's readers take a data file's columns by name, so a rename in the
catalog alone would read the old files as empty columns: each dataset is
written again under the new names, in one commit of its own.
"""

from __future__ import annotations

from dataclasses import replace

import polars as pl
from equitylake_core.lake import Lake
from equitylake_core.read import load as read
from equitylake_core.spec import DatasetSpec

from usequity.datasets.corporate_actions.classes import before_rewrite

MIGRATION = "shared-column-names"

#: Each dataset's columns by their old name.
RENAMED: dict[str, dict[str, str]] = {
    "daily_bars": {"date": "trade_date"},
    "official_closes": {"date": "trade_date"},
    "returns": {"date": "trade_date"},
    "trading_calendar": {"date": "trade_date"},
    "security_events": {"date": "event_date", "event": "event_type"},
    "corporate_actions": {"action": "action_type"},
    "securities": {"type": "asset_type", "delisted": "delist_date"},
    "security_attributes": {"type": "asset_type"},
    "cover_pages": {"as_of": "as_of_date"},
}
#: Columns stored with another type before, by dataset.
RETYPED: dict[str, dict[str, str]] = {"daily_bars": {"volume": "DOUBLE"}}


def _stored(lake: Lake, dataset: str) -> dict[str, str] | None:
    with lake.catalog() as catalog:
        if not catalog.has_table(dataset):
            return None
        return catalog.column_types(dataset)


def _owed(lake: Lake, dataset: str) -> bool:
    stored = _stored(lake, dataset)
    if stored is None:
        return False
    spec = lake.registry[dataset]
    if any(old in stored for old in RENAMED.get(dataset, {})):
        return True
    canonical = {name: kind for name, kind in spec.columns.items()}
    with lake.catalog() as catalog:
        return any(
            name in stored and stored[name] != catalog.canonical_type(canonical[name])
            for name in RETYPED.get(dataset, {})
        )


def owes_names(lake: Lake) -> bool:
    """Whether a stored dataset still has a column under its old name or type."""
    return any(_owed(lake, dataset) for dataset in RENAMED.keys() | RETYPED.keys())


def _old_spec(spec: DatasetSpec, stored: dict[str, str]) -> DatasetSpec:
    back = {new: old for old, new in RENAMED.get(spec.name, {}).items()}
    retyped = RETYPED.get(spec.name, {})

    def name(column: str) -> str:
        return back[column] if back.get(column) in stored else column

    columns = {
        name(column): retyped.get(column, kind)
        for column, kind in spec.columns.items()
        if name(column) in stored
    }
    return replace(
        spec,
        columns=columns,
        key=tuple(name(column) for column in spec.key),
        time=None if spec.time is None else name(spec.time),
        sort=tuple(name(column) for column in spec.sort),
        order=tuple(name(column) for column in spec.order),
        rules=(),
        prices=(),
    )


def migrate(lake: Lake, *, apply: bool) -> dict[str, int]:
    """Write each dataset that owes it again under the shared names.

    Reports the rows written again (``affected``) and each dataset's.
    """
    report: dict[str, int] = {"affected": 0}
    for dataset in sorted(RENAMED.keys() | RETYPED.keys()):
        if not _owed(lake, dataset):
            continue
        spec = lake.registry[dataset]
        stored = _stored(lake, dataset)
        assert stored is not None
        old = _old_spec(spec, stored)
        with lake.catalog() as catalog:
            rows = read(catalog, old)
        renamed = {old: new for old, new in RENAMED.get(dataset, {}).items() if old in rows.columns}
        rows = rows.rename(renamed)
        if dataset == "corporate_actions":
            rows = before_rewrite(rows)
        retyped = RETYPED.get(dataset, {})
        if retyped:
            whole = pl.all_horizontal(
                pl.col(column).is_null() | (pl.col(column) == pl.col(column).round())
                for column in retyped
            )
            if not rows.select(whole.all()).item():
                raise ValueError(f"{dataset}: a value of {', '.join(retyped)} is not whole")
        report[dataset] = rows.height
        report["affected"] += rows.height
        if apply:
            with lake.write(MIGRATION) as write:
                write.rebuild(dataset)
                if write.replace(dataset, rows) != rows.height:
                    raise ValueError(f"{dataset}: rows written again were rejected")
                write.commit(message=f"{dataset}: shared column names")
    return report
