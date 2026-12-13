"""Which price a daily bar's ``close`` is.

A vendor's daily bar closes on its last sale. The close exchanges, indices
and most data vendors use is the listing venue's official close, which
``official_closes`` keeps as fetched, with its own coverage, because it comes
later and from the tape. A stored bar has both: ``close`` is the official
close where one is known, else the last sale; ``last`` is always the last
sale; ``close_basis`` says which ``close`` is.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import polars as pl
from duckdb import CatalogException
from equitylake_core.lake import Lake
from equitylake_core.read import load as read

#: What ``close`` can be, in the order it is chosen.
BASES = ("official_close", "closing_auction", "last_sale")

_KEY = ["trade_date", "symbol"]


def priced(bars: pl.DataFrame, official: pl.DataFrame | None = None) -> pl.DataFrame:
    """*bars* as a vendor gives them (``close`` its last sale) with ``close``,
    ``last`` and ``close_basis`` as stored.

    *official* has ``trade_date``, ``symbol``, ``price`` and ``basis`` rows of
    ``official_closes``; a bar without one closes on its last sale.
    """
    sale = bars.with_columns(pl.col("close").alias("last"))
    if official is None or official.is_empty():
        return sale.with_columns(_basis(pl.lit(None, dtype=pl.String)))
    joined = sale.join(
        official.select(*_KEY, pl.col("price").alias("_price"), pl.col("basis").alias("_basis")),
        on=_KEY,
        how="left",
    )
    return joined.with_columns(
        pl.coalesce("_price", "last").alias("close"), _basis(pl.col("_basis"))
    ).drop("_price", "_basis")


def _basis(official: pl.Expr) -> pl.Expr:
    return (
        pl.when(official.is_not_null())
        .then(official)
        .when(pl.col("last").is_not_null())
        .then(pl.lit("last_sale"))
        .otherwise(pl.lit(None, dtype=pl.String))
        .alias("close_basis")
    )


def put(write, lake: Lake, bars: pl.DataFrame) -> int:
    """Write vendor *bars* to ``daily_bars`` on *write*, closing on the official
    closes *lake* already holds for them; returns the rows accepted."""
    return write.put("daily_bars", priced(bars, _stored(lake, "official_closes", bars)))


def reprice(write, lake: Lake, official: pl.DataFrame) -> int:
    """Rewrite the stored bars that the newly written *official* closes price;
    returns the bars rewritten."""
    if official.is_empty():
        return 0
    stored = _stored(lake, "daily_bars", official)
    if stored.is_empty():
        return 0
    sale = stored.drop("close", "close_basis").rename({"last": "close"})
    return write.put("daily_bars", priced(sale, official).select(stored.columns))


def _stored(lake: Lake, dataset: str, keys: pl.DataFrame) -> pl.DataFrame:
    """*dataset*'s rows at the ``trade_date``/``symbol`` pairs of *keys*."""
    if keys.is_empty():
        return pl.DataFrame()
    try:
        found = Lake.load(
            lake,
            dataset,
            start=keys["trade_date"].min(),
            end=keys["trade_date"].max(),
            where=pl.col("symbol").is_in(keys["symbol"].unique().to_list()),
        )
    except CatalogException as exc:
        if f"Table with name {dataset} does not exist" not in str(exc):
            raise
        return pl.DataFrame()
    return found.join(keys.select(_KEY).unique(), on=_KEY, how="semi")


#: The upgrade that gives bars stored before ``last`` and ``close_basis`` both.
MIGRATION = "daily-bars-official-close"


def owes_closes(lake: Lake) -> bool:
    """Whether a stored bar with a price has no ``close_basis`` yet."""
    with lake.catalog() as catalog:
        if not catalog.has_table("daily_bars"):
            return False
        if "close_basis" not in catalog.column_types("daily_bars"):
            return True
        row = catalog.execute(
            "SELECT 1 FROM daily_bars WHERE close_basis IS NULL AND close IS NOT NULL LIMIT 1"
        ).fetchone()
    return row is not None


def migrate(lake: Lake, *, apply: bool) -> dict[str, int]:
    """Give every stored bar ``last`` (its old ``close``), and ``close`` and
    ``close_basis`` from ``official_closes``; one write a month.

    A bar that already has a ``close_basis`` is left alone, so a stopped run
    resumes. Reports the bars it rewrote (``affected``) and how many of them
    now close on an official price.
    """
    spec = lake.registry["daily_bars"]
    with lake.catalog() as catalog:
        stored = set(catalog.column_types("daily_bars"))
        months = [
            row[0]
            for row in catalog.execute(
                "SELECT DISTINCT date_trunc('month', trade_date)::DATE FROM daily_bars ORDER BY 1"
            ).fetchall()
        ]
    old = replace(
        spec,
        columns={name: kind for name, kind in spec.columns.items() if name in stored},
        rules=(),
        prices=(),
    )
    affected = official = 0
    for month in months:
        end = (month.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        with lake.catalog() as catalog:
            rows = read(catalog, old, start=month, end=end)
        if "close_basis" in rows.columns:
            rows = rows.filter(pl.col("close_basis").is_null() & pl.col("close").is_not_null())
        if rows.is_empty():
            continue
        sale = rows.drop([name for name in ("last", "close_basis") if name in rows.columns])
        bars = priced(sale, _stored(lake, "official_closes", sale)).select(list(spec.columns))
        affected += bars.height
        official += bars.filter(pl.col("close_basis") != "last_sale").height
        if apply:
            with lake.write(MIGRATION) as write:
                if write.put("daily_bars", bars) != bars.height:
                    raise ValueError(f"daily_bars {month:%Y-%m}: rewritten bars were rejected")
                write.commit(message=f"daily_bars {month:%Y-%m}: last and close_basis")
    return {"affected": affected, "official": official}
