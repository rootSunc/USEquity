"""The closing prices used to derive adjustment factors, and the factors from the lake."""

from __future__ import annotations

import polars as pl
from equitylake_core.lake import Lake

from usequity.datasets.adj_factors import derive, infer, needed_sessions


def factors(
    lake: Lake,
    actions: pl.DataFrame,
    history: pl.DataFrame,
    bars: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """``adj_factors`` from *actions*, the stored bars (or *bars*, when replacing them) and 8-Ks.

    The splits are inferred from the whole history's jumps, read with four
    columns and kept only where a close jumps (a few hundred rows); the
    recorded actions read only the closes they look at (:func:`closes`).
    """
    if bars is None:
        prices = closes(lake, actions, history)
        whole = Lake.load(lake, "daily_bars", columns=["symbol", "trade_date", "close", "volume"])
    else:
        prices = bars.select("symbol", "trade_date", "close", "volume")
        whole = bars.select("symbol", "trade_date", "close", "volume")
    found = infer.jumps(whole, history)
    del whole
    charters = _present(
        lake,
        "filings",
        ["cik", "filed", "items"],
        pl.col("form").is_in(["8-K", "8-K/A"])
        & pl.col("items").str.contains(infer.CHARTER_ITEM, literal=True),
    )
    types = _present(lake, "securities", ["security_id", "asset_type", "cik"], None)
    return derive(actions, prices, history, jumps=found, filings=charters, types=types)


def _present(lake: Lake, name: str, columns: list[str], where) -> pl.DataFrame:
    """*columns* of *name*, or none of its rows while it is not stored yet."""
    with lake.catalog() as catalog:
        stored = catalog.has_table(name)
    if stored:
        return Lake.load(lake, name, columns=columns, where=where)
    spec = lake.registry[name]
    types = {"DATE": pl.Date, "TIMESTAMPTZ": pl.Datetime("us", "UTC")}
    return pl.DataFrame(schema={c: types.get(spec.columns[c], pl.String) for c in columns})


def closes(
    lake: Lake, actions: pl.DataFrame | None = None, history: pl.DataFrame | None = None
) -> pl.DataFrame:
    """Every stored session's close for pricing dividends: ``symbol``, ``trade_date``, ``close``, ``volume``.

    A bar's ``close`` is already the official close where one is known
    (:mod:`usequity.datasets.daily_bars.closes`). Given the *actions* to derive
    factors from (and ``security_attributes``), only the sessions that derivation
    reads (:func:`adj_factors.needed_sessions`); the factors come out the same,
    and the whole price history (27 million rows in 2026) is never held at once.
    """
    if actions is None:
        return Lake.load(lake, "daily_bars", columns=["symbol", "trade_date", "close", "volume"])
    priced = Lake.load(lake, "daily_bars", columns=["symbol", "trade_date"], where=_HAS_CLOSE)
    wanted = needed_sessions(actions, priced, history)
    del priced
    keys = wanted.select(_KEY.alias("_key"))["_key"]
    return Lake.load(
        lake,
        "daily_bars",
        columns=["symbol", "trade_date", "close", "volume"],
        where=_KEY.is_in(keys.implode()),
    )


_HAS_CLOSE = pl.col("close").is_not_null()
#: One string per ticker and day, to pick rows by while they are read.
_KEY = pl.concat_str([pl.col("symbol"), pl.col("trade_date").cast(pl.String)], separator="|")
