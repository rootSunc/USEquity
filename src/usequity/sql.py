"""SQL over a lake: every dataset as a view, all of them at one snapshot.

A view holds a dataset's rows as stored, with its declared columns: no
adjustment, no point-in-time cut, no identity join (those are ``load``'s).
The market's table macros give the adjusted reads: ``daily_bars_hfq``,
``daily_bars_qfq`` and ``daily_bars_total_return(start_date, end_date,
symbols := [...])`` return what ``load("daily_bars", adjust=...)`` does.
The catalog is opened read-only, so a statement cannot change the lake.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

import duckdb
import polars as pl
from equitylake_core.catalog import ALIAS, quote_identifier
from equitylake_core.lake import Lake
from equitylake_core.lock import lake_read
from equitylake_core.read import empty


@dataclass(frozen=True)
class Views:
    """An open connection whose views read one snapshot of a lake."""

    con: duckdb.DuckDBPyConnection
    snapshot: int
    #: The datasets stored at this snapshot. Every other dataset is a view with
    #: no rows, except the :attr:`unreadable` ones.
    datasets: tuple[str, ...]
    #: Datasets stored at this snapshot without a key column they have now
    #: (renamed since), and so without a view: the name, and why.
    unreadable: dict[str, str]

    def frame(self, sql: str) -> pl.DataFrame:
        return self.con.sql(sql).pl()

    def value(self, sql: str):
        rows = self.con.execute(sql).fetchall()
        return rows[0][0] if rows else None


@contextmanager
def views(lake: Lake, snapshot: int | None = None) -> Iterator[Views]:
    """Views named after the datasets, reading *snapshot* (the latest when ``None``).

    The snapshot and its files stay in place until the block ends.
    """
    with lake_read(lake.root), lake.catalog() as catalog, catalog.pin_snapshot(snapshot) as at:
        con = catalog.con
        made, unreadable = [], {}
        for name in lake.registry.names():
            spec = lake.registry[name]
            try:
                stored = catalog.column_types(name, at) if catalog.has_table(name) else None
            except duckdb.CatalogException:
                stored = None  # made after this snapshot
            if stored is None:
                # Nothing written yet: the dataset's columns, and no rows.
                con.register(f"_empty_{name}", empty(catalog, spec))
                con.execute(
                    f"CREATE TEMP VIEW {quote_identifier(name)} AS "
                    f"SELECT * FROM {quote_identifier('_empty_' + name)}"
                )
                continue
            lacking = [column for column in spec.key if column not in stored]
            if lacking:
                unreadable[name] = (
                    f"at snapshot {at} it has no {', '.join(lacking)}: it predates the "
                    "dataset's current columns"
                )
                continue
            now = catalog.column_types(name)
            columns = ", ".join(
                quote_identifier(column)
                if column in stored
                else f"CAST(NULL AS {now.get(column, 'VARCHAR')}) AS {quote_identifier(column)}"
                for column in spec.columns
            )
            con.execute(
                f"CREATE TEMP VIEW {quote_identifier(name)} AS SELECT {columns} "
                f"FROM {ALIAS}.{quote_identifier(name)} AT (VERSION => {int(at)})"
            )
            made.append(name)
        for name in lake.registry.names():
            if name not in unreadable:
                for statement in lake.adjustment.views(name):
                    con.execute(statement)
        yield Views(con, at, tuple(made), unreadable)


def query(lake: Lake, sql: str, *, snapshot: int | None = None) -> pl.DataFrame:
    """The result of one read-only statement over the lake's dataset views."""
    with views(lake, snapshot) as found:
        return found.frame(sql)
