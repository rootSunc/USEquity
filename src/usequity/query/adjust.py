"""How this market adjusts prices: the core ``Adjustment`` it gives the lake.

A factor row is one ex-date's own multiplier for every earlier price of the
security, followed through every ticker the security had: a split under
today's ticker restates the bars stored under an earlier one, and not those
of another security that used either ticker.

The core asks for the backward-adjusted (``hfq``) factor of each bar, which
here is the product of the inverse price multipliers (splits, reverse
splits, stock dividends and spin-offs, CRSP's cfacpr) on or before the bar's
day, so the security's first bar keeps its price. ``qfq`` and
``total_return`` are the core's: ``qfq`` anchors that series on the read's
last bar, and ``total_return`` also folds in cash dividends. The share
multipliers alone (cfacshr) are ``share_factor``, so the read gets
``adj_volume``.
"""

from __future__ import annotations

from datetime import date

import polars as pl
from equitylake_core.market import Read
from equitylake_core.sql import AdjustmentSql, adjustment_macros

from usequity.intervals import attach
from usequity.query.identity import OWNER

# On Core 0.4 this market's hfq already applies just splits and spin-offs.
SPLIT_ONLY_MODE = "split_only" if "split_only" in AdjustmentSql().modes else "hfq"

#: English aliases mapped onto the canonical core adjustment modes.
ADJUST_ALIASES: dict[str, str] = {
    "split": "qfq",
    "forward": "qfq",
    "backward": "hfq",
}

#: All accepted ``adjust`` values (English aliases plus canonical core modes).
ADJUST_MODES: tuple[str, ...] = (
    "split",
    "split_only",
    "backward",
    "total_return",
    "qfq",
    "hfq",
    "forward",
)


def normalize_adjust(mode: str | None) -> str | None:
    """Map an English adjustment alias onto its canonical core mode."""
    if mode is None:
        return None
    return ADJUST_ALIASES.get(mode, mode)


def _owned(frame: pl.DataFrame) -> pl.DataFrame:
    if "security_id" not in frame.columns:
        frame = frame.with_columns(pl.lit(None, dtype=pl.String).alias("security_id"))
    return frame.with_columns(OWNER.alias("entity"))


def _cumulative(bars: pl.DataFrame, factors: pl.DataFrame) -> pl.DataFrame:
    """Each bar's key and owner with the products of the inverse price, share
    and dividend multipliers on or before its day."""
    steps = (
        _owned(factors)
        .group_by("entity", "ex_date")
        .agg(
            pl.col("price_factor").product(),
            pl.col("share_factor").product(),
            pl.col("dividend_factor").product(),
        )
        .sort("entity", "ex_date")
        .select(
            "entity",
            "ex_date",
            (1.0 / pl.col("price_factor")).cum_prod().over("entity").alias("factor"),
            (1.0 / pl.col("share_factor")).cum_prod().over("entity").alias("share_factor"),
            (1.0 / pl.col("dividend_factor")).cum_prod().over("entity").alias("_dividend"),
        )
    )
    return (
        _owned(bars)
        .select("symbol", "trade_date", "entity")
        .sort("entity", "trade_date")
        .join_asof(
            steps,
            left_on="trade_date",
            right_on="ex_date",
            by="entity",
            strategy="backward",
            check_sortedness=False,
        )
        .select(
            "symbol",
            "trade_date",
            pl.col("factor").fill_null(1.0),
            pl.col("factor").fill_null(1.0).alias("split_factor"),
            pl.col("share_factor").fill_null(1.0),
            "entity",
            pl.col("_dividend").fill_null(1.0),
        )
    )


def _factor_symbols(bars: pl.DataFrame, history: pl.DataFrame) -> list[str] | None:
    """All tickers ever used by the requested securities, including before the read."""
    if "security_id" not in bars.columns or history.is_empty():
        return None
    ids = bars["security_id"].unique()
    if len(ids) > 128 or ids.null_count() or not len(ids):
        return None
    owners = ids.to_list()
    if any(not isinstance(key, str) or key.startswith("ticker:") for key in owners):
        return None
    aliases = history.filter(pl.col("security_id").is_in(owners))["symbol"]
    return sorted(set(aliases.drop_nulls().to_list()) | set(bars["symbol"].drop_nulls().to_list()))


class SplitAdjustment:
    """Splits and spin-offs for ``hfq``/``qfq``; cash dividends as well for ``total_return``."""

    def inputs(self, mode: str) -> tuple[str, ...]:
        return ("adj_factors", "security_attributes")

    def factors(
        self, bars: pl.DataFrame, start: date | None, end: date | None, read: Read
    ) -> pl.DataFrame:
        history = read("security_attributes", missing_ok=True)
        tickers = _factor_symbols(bars, history)
        if tickers:
            stored = read("adj_factors", symbols=tickers, missing_ok=True)
            if not stored.is_empty():
                return _cumulative(bars, attach(stored, history, "ex_date"))

        # Distinguish an entirely absent table from securities without actions.
        # The latter still receive exact unit multipliers from _cumulative.
        stored = read("adj_factors", missing_ok=True)
        if stored.is_empty():
            return pl.DataFrame(
                schema={"symbol": pl.String, "trade_date": pl.Date, "factor": pl.Float64}
            )
        return _cumulative(bars, attach(stored, history, "ex_date"))

    def reinvested(
        self, joined: pl.DataFrame, start: date | None, end: date | None, read: Read
    ) -> pl.DataFrame:
        return joined.with_columns(pl.col("factor") * pl.col("_dividend"))

    def views(self, dataset: str) -> tuple[str, ...]:
        if dataset != "daily_bars":
            return ()
        from usequity.datasets.daily_bars import SPEC

        # A when-issued line trades beside its security and names nothing.
        spec = AdjustmentSql(
            bars="daily_bars",
            time=SPEC.time or "trade_date",
            prices=SPEC.prices,
            factors="adj_factors",
            identity="security_attributes",
            identity_where="s.line IS NULL OR s.line <> 'when_issued'",
        )
        macros = adjustment_macros(spec)
        if SPLIT_ONLY_MODE != "split_only":
            hfq = macros[spec.modes.index(SPLIT_ONLY_MODE)]
            macros += (hfq.replace("daily_bars_hfq(", "daily_bars_split_only(", 1),)
        return macros
