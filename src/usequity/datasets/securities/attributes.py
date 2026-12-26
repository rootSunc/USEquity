"""From the stored ``symbol_history`` to ``security_attributes``, without asking a source.

``symbol_history`` started every first interval no change bounds on
1970-01-01, "since before anything says otherwise". ``security_attributes``
keeps the same intervals and identifiers but dates such a start by the
ticker's first stored bar when that dates a listing, and leaves it empty
otherwise (:func:`~usequity.datasets.securities.build.listing_start`). It
adds what the reference list says of each ticker, which the lake keeps only
for a security's latest ticker until the next weekly rebuild fills the rest,
and how each interval ended.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import polars as pl
from equitylake_core.coverage import ATTEMPTS
from equitylake_core.lake import Lake
from equitylake_core.read import load as read
from equitylake_core.spec import DatasetSpec

from usequity.datasets import corporate_actions
from usequity.datasets.corporate_actions.classes import before_rewrite
from usequity.datasets.securities import when_issued
from usequity.datasets.securities.build import FLOOR, listing_start
from usequity.datasets.securities.source import ATTRIBUTES_SCHEMA, first_bars
from usequity.datasets.securities.spec import ATTRIBUTES

MIGRATION = "security-attributes"
#: The table ``security_attributes`` replaces, as it was declared.
OLD = DatasetSpec(
    name="symbol_history",
    columns={
        "symbol": "VARCHAR",
        "start_date": "DATE",
        "end_date": "DATE",
        "security_id": "VARCHAR",
        "basis": "VARCHAR",
    },
    key=("symbol", "start_date"),
)


def owes_attributes(lake: Lake) -> bool:
    """Whether the lake still keeps ``symbol_history``."""
    return _has(lake, OLD.name)


def _has(lake: Lake, table: str) -> bool:
    with lake.catalog() as catalog:
        return catalog.has_table(table)


def from_history(
    history: pl.DataFrame,
    securities: pl.DataFrame,
    firsts: dict[str, date],
    since: date | None,
) -> pl.DataFrame:
    """The ``security_attributes`` rows of stored ``symbol_history`` and ``securities``."""
    never = date(9999, 12, 31)
    rows = []
    for row in history.iter_rows(named=True):
        if row["start_date"] is None or row["start_date"] <= FLOOR:
            start, basis = listing_start(row["symbol"], row["end_date"], firsts.get, since)
        else:
            start, basis = row["start_date"], "stated"
        rows.append({**row, "start_date": start, "start_basis": basis, "_from": row["start_date"]})
    frame = pl.DataFrame(
        rows,
        schema={
            **{name: kind for name, kind in ATTRIBUTES_SCHEMA.items() if name in history.columns},
            "start_basis": pl.String,
            "_from": pl.Date,
        },
    )
    latest = (
        frame.sort(pl.col("end_date").fill_null(never), pl.col("_from"), pl.col("symbol"))
        .group_by("security_id", maintain_order=True)
        .last()
        .select("security_id", pl.col("symbol").alias("_latest"), pl.col("_from").alias("_at"))
    )
    described = securities.select(
        "security_id", pl.col("symbol").alias("_latest"), "name", "asset_type", "exchange"
    )
    joined = frame.join(latest, on="security_id", how="left").with_columns(
        ((pl.col("symbol") == pl.col("_latest")) & (pl.col("_from") == pl.col("_at"))).alias(
            "_is_latest"
        )
    )
    joined = joined.join(described, on=["security_id", "_latest"], how="left").with_columns(
        [
            pl.when(pl.col("_is_latest")).then(pl.col(name)).alias(name)
            for name in ("name", "asset_type", "exchange")
        ]
    )
    status = (
        pl.when(pl.col("end_date").is_null())
        .then(pl.lit("listed"))
        .when(pl.col("_is_latest"))
        .then(pl.lit("delisted"))
        .otherwise(pl.lit("renamed"))
    )
    return joined.with_columns(
        status.alias("status"), pl.lit(None, pl.String).alias("line")
    ).select(list(ATTRIBUTES.columns))


def migrate(lake: Lake, *, apply: bool) -> dict[str, int]:
    """Replace ``symbol_history`` with ``security_attributes`` in one write.

    Reports the intervals (``affected``), how many starts each basis dates, and the
    statuses. Corporate actions the vendor filed under a security's later
    ticker, which the 1970 starts let through, are moved to the ticker of
    their day (:func:`~usequity.datasets.corporate_actions.refile`). The
    latest weekly refresh ``symbol_history`` recorded carries over, so the
    migration itself does not make the identity rebuild owed.
    """
    with lake.catalog() as catalog:
        history = read(catalog, OLD)
        refreshed = (
            catalog.records(ATTEMPTS, "dataset, period")
            .filter(pl.col("dataset") == OLD.name)["period"]
            .to_list()
        )
    firsts, since = first_bars(lake)
    securities = Lake.load(lake, "securities")
    frame = from_history(history, securities, firsts, since)
    frame, securities, folded = when_issued.fold(frame.drop("line"), securities)
    frame = frame.select(list(ATTRIBUTES.columns))
    actions = Lake.load(lake, "corporate_actions") if _has(lake, "corporate_actions") else None
    report = {"affected": frame.height, "when_issued_folded": folded}
    for column in ("start_basis", "status"):
        for value, count in frame.group_by(column).len().iter_rows():
            report[f"{column}:{value}"] = count
    if actions is not None:
        actions, moved, copies = corporate_actions.refile(before_rewrite(actions), frame)
        report["actions_refiled"], report["action_copies_dropped"] = moved, copies
    if apply:
        with lake.write(MIGRATION) as write:
            if write.replace(ATTRIBUTES.name, frame) != frame.height:
                raise ValueError("security_attributes: migrated intervals were rejected")
            if write.replace("securities", securities) != securities.height:
                raise ValueError("securities: migrated securities were rejected")
            if actions is not None and (
                report["actions_refiled"] or report["action_copies_dropped"]
            ):
                if write.replace("corporate_actions", actions) != actions.height:
                    raise ValueError("corporate_actions: migrated actions were rejected")
            write.retire(OLD.name)
            if refreshed:
                write.empty(ATTRIBUTES.name, [max(refreshed)])
            write.commit(message="symbol_history becomes security_attributes")
    return report


LINES = "security-attributes-lines"


def owes_lines(lake: Lake) -> bool:
    """Whether stored ``security_attributes`` predate ``line`` (when-issued lines unfolded)."""
    if not _has(lake, ATTRIBUTES.name):
        return False
    with lake.catalog() as catalog:
        if "line" not in catalog.column_types(ATTRIBUTES.name):
            return True
        found = catalog.execute(
            f"SELECT count(*) FROM {ATTRIBUTES.name} WHERE line IS NULL"
        ).fetchone()
    return bool(found and found[0])


def migrate_lines(lake: Lake, *, apply: bool) -> dict[str, int]:
    """Give stored intervals ``line`` and when-issued intervals to their securities."""
    with lake.catalog() as catalog:
        stored = set(catalog.column_types(ATTRIBUTES.name))
    old = replace(
        ATTRIBUTES,
        columns={k: v for k, v in ATTRIBUTES.columns.items() if k in stored and k != "line"},
        rules=(),
        interval=None,
    )
    with lake.catalog() as catalog:
        attributes = read(catalog, old)
    securities = Lake.load(lake, "securities")
    frame, kept, folded = when_issued.fold(attributes, securities)
    frame = frame.select(list(ATTRIBUTES.columns))
    report = {
        "affected": frame.height,
        "when_issued_folded": folded,
        "securities_removed": securities.height - kept.height,
    }
    if apply:
        with lake.write(LINES) as write:
            if write.replace(ATTRIBUTES.name, frame) != frame.height:
                raise ValueError("security_attributes: intervals were rejected")
            write.replace("securities", kept)
            write.commit(message="when-issued lines join their securities")
    return report
