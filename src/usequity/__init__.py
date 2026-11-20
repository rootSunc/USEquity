"""USEquity: the US market package of EquityLake Core."""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

import polars as pl
from equitylake_core.lake import Lake

from usequity.adjust import apply_adjustment
from usequity.identity import attach, intervals_for, within
from usequity.market import REGISTRY

__version__ = "0.2.0"

#: Environment variable naming the lake directory.
ROOT_ENV = "USEQUITY_ROOT"
#: Where the lake is when nothing says otherwise, relative to the working directory.
DEFAULT_ROOT = Path("data") / "us-lake"


def lake_root(root: str | Path | None = None) -> Path:
    """The lake directory: *root*, else ``USEQUITY_ROOT``, else ``data/us-lake``."""
    return Path(root or os.environ.get(ROOT_ENV) or DEFAULT_ROOT).expanduser()


class USLake(Lake):
    """A lake of US datasets, read by security as well as by ticker."""

    def load(
        self,
        dataset: str,
        *,
        start=None,
        end=None,
        columns=None,
        snapshot: int | None = None,
        where=None,
        symbols=None,
        as_of=None,
        adjust: str | None = None,
    ) -> pl.DataFrame:
        """The rows of *dataset*; one keyed by ticker and day also gets ``security_id``.

        *symbols* names securities, not tickers: ``["META"]`` returns the
        company's rows from when it traded as FB too, and none of an earlier
        security that used the ticker META. A symbol means the security that
        holds it now or held it last; with *as_of*, the one that held it on
        that day. Rows no ``symbol_history`` interval covers have a NULL
        ``security_id``.

        *adjust* restates ``daily_bars`` prices: ``split`` for splits, or
        ``total_return`` for splits and USD cash dividends. The newest price
        stays the raw price.
        """
        if adjust is not None and dataset != "daily_bars":
            raise ValueError(f"{dataset} has no adjustment")
        spec = self.registry[dataset]
        by_ticker = "symbol" in spec.key and spec.time is not None
        if not by_ticker:
            if symbols is not None:
                raise ValueError(f"{dataset} is not keyed by ticker and day")
            return super().load(
                dataset, start=start, end=end, columns=columns, snapshot=snapshot, where=where
            )
        history = super().load("symbol_history", snapshot=snapshot)
        spans = None
        if symbols is not None:
            day = date.fromisoformat(as_of) if isinstance(as_of, str) else as_of
            spans = intervals_for(history, list(symbols), day)
            named = pl.col("symbol").is_in(spans["symbol"].unique().to_list())
            where = named if where is None else named & where
        frame = super().load(dataset, start=start, end=end, snapshot=snapshot, where=where)
        if spans is not None:
            frame = within(frame, spans, spec.time)
        frame = attach(frame, history, spec.time)
        if adjust is not None:
            factors = super().load("adj_factors", snapshot=snapshot)
            if factors.is_empty():
                raise ValueError("no adjustment factors: run `usequity update --actions`")
            frame = apply_adjustment(frame, attach(factors, history, "ex_date"), adjust)
        wanted = list(columns) if columns is not None else list(spec.columns)
        unknown = [column for column in wanted if column not in spec.columns]
        if unknown:
            raise ValueError(f"{dataset} has no column(s) {', '.join(unknown)}")
        return frame.select(*wanted, "security_id")


def open_lake(root: str | Path | None = None) -> USLake:
    """The US lake at *root* (see :func:`lake_root`); it must have been made with ``usequity init``."""
    return USLake(lake_root(root), REGISTRY)


__all__ = [
    "DEFAULT_ROOT",
    "REGISTRY",
    "ROOT_ENV",
    "USLake",
    "__version__",
    "lake_root",
    "open_lake",
]
