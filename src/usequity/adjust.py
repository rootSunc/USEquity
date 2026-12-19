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

from usequity.identity import OWNER
from usequity.intervals import attach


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
            pl.col("share_factor").fill_null(1.0),
            "entity",
            pl.col("_dividend").fill_null(1.0),
        )
    )


class SplitAdjustment:
    """Splits and spin-offs for ``hfq``/``qfq``; cash dividends as well for ``total_return``."""

    def inputs(self, mode: str) -> tuple[str, ...]:
        return ("adj_factors", "security_attributes")

    def factors(
        self, bars: pl.DataFrame, start: date | None, end: date | None, read: Read
    ) -> pl.DataFrame:
        stored = read("adj_factors", missing_ok=True)
        if stored.is_empty():
            return pl.DataFrame(
                schema={"symbol": pl.String, "trade_date": pl.Date, "factor": pl.Float64}
            )
        history = read("security_attributes", missing_ok=True)
        return _cumulative(bars, attach(stored, history, "ex_date"))

    def reinvested(
        self, joined: pl.DataFrame, start: date | None, end: date | None, read: Read
    ) -> pl.DataFrame:
        return joined.with_columns(pl.col("factor") * pl.col("_dividend"))

    def views(self, dataset: str) -> tuple[str, ...]:
        if dataset != "daily_bars":
            return ()
        from usequity.datasets.daily_bars import SPEC

        return tuple(_macro(mode, SPEC.prices) for mode in ("hfq", "qfq", "total_return"))


#: The intervals that name a bar's security: a when-issued line trades beside
#: its security and names nothing (``usequity.intervals.IDENTITY``).
_INTERVALS = (
    # Qualified: inside a macro a bare ``start_date`` is the macro's parameter.
    "SELECT s.symbol, s.start_date AS _from, s.end_date AS _until, s.security_id "
    "FROM security_attributes s "
    "WHERE s.line IS NULL OR s.line <> 'when_issued'"
)


def _owner(rows: str, time: str) -> str:
    """*rows* with ``_entity``: the security whose interval holds the row, else the ticker."""
    return (
        f"SELECT r.*, a.security_id AS _security, "
        f"coalesce(a.security_id, 'ticker:' || r.symbol) AS _entity FROM {rows} r "
        "LEFT JOIN intervals a ON a.symbol = r.symbol "
        f"AND (a._from IS NULL OR r.{time} >= a._from) "
        f"AND (a._until IS NULL OR r.{time} <= a._until) "
        f"QUALIFY row_number() OVER (PARTITION BY r.symbol, r.{time} "
        "ORDER BY a._from NULLS FIRST, a.security_id) = 1"
    )


def _macro(mode: str, prices) -> str:
    """The SQL twin of ``load("daily_bars", adjust=mode, start=..., end=..., symbols=...)``.

    ``symbols`` name securities as in ``load``: each the one that holds the
    ticker now or held it last, read through every ticker it had. ``qfq``
    anchors each security on its last bar in the window, as ``load``.
    """
    factor = {
        "hfq": "f.factor",
        "total_return": "f.factor * f.dividend",
        "qfq": "f.factor / q.factor",
    }[mode]
    shares = "f.shares / q.shares" if mode == "qfq" else "f.shares"
    anchor = (
        """,
            anchors AS (
                SELECT _entity, arg_max(factor, trade_date) AS factor,
                       arg_max(shares, trade_date) AS shares
                FROM factored GROUP BY _entity
            )"""
        if mode == "qfq"
        else ""
    )
    joined = "JOIN anchors q USING (_entity)" if mode == "qfq" else ""
    adjusted = ",\n                ".join(
        f"f.{price} * ({factor}) AS adj_{price}" for price in prices
    )
    return f"""
        CREATE OR REPLACE TEMP MACRO daily_bars_{mode}(start_date, end_date, symbols := NULL) AS TABLE (
            WITH intervals AS ({_INTERVALS}),
            named AS (
                -- A ticker names the security that holds it now or held it last,
                -- and a ticker no interval knows names itself (``Identity.named``).
                SELECT coalesce((
                    SELECT a.security_id FROM intervals a WHERE a.symbol = w.symbol
                    ORDER BY coalesce(a._until, DATE '9999-12-31') DESC, a._from DESC NULLS LAST
                    LIMIT 1
                ), 'ticker:' || w.symbol) AS _entity
                FROM (SELECT unnest(symbols) AS symbol) w
            ),
            tickers AS (
                SELECT symbol FROM intervals WHERE security_id IN (SELECT _entity FROM named)
                UNION SELECT unnest(symbols)
            ),
            bars AS (
                SELECT * FROM daily_bars
                WHERE (start_date IS NULL OR trade_date >= CAST(start_date AS DATE))
                  AND (end_date IS NULL OR trade_date <= CAST(end_date AS DATE))
                  AND (symbols IS NULL OR symbol IN (SELECT symbol FROM tickers))
            ),
            owned AS (
                SELECT * FROM ({_owner("bars", "trade_date")})
                WHERE symbols IS NULL OR _entity IN (SELECT _entity FROM named)
            ),
            events AS (
                SELECT _entity, ex_date, product(price_factor) AS price,
                       product(share_factor) AS shares, product(dividend_factor) AS dividend
                FROM ({_owner("adj_factors", "ex_date")}) GROUP BY _entity, ex_date
            ),
            steps AS (
                SELECT _entity, ex_date,
                    product(1.0 / price) OVER running AS factor,
                    product(1.0 / shares) OVER running AS shares,
                    product(1.0 / dividend) OVER running AS dividend
                FROM events
                WINDOW running AS (PARTITION BY _entity ORDER BY ex_date ROWS UNBOUNDED PRECEDING)
            ),
            factored AS (
                SELECT b.*, coalesce(s.factor, 1.0) AS factor, coalesce(s.shares, 1.0) AS shares,
                       coalesce(s.dividend, 1.0) AS dividend
                FROM owned b ASOF LEFT JOIN steps s
                  ON b._entity = s._entity AND b.trade_date >= s.ex_date
            ){anchor}
            SELECT f.* EXCLUDE (_security, _entity, factor, shares, dividend),
                f._security AS security_id,
                {adjusted},
                f.volume / ({shares}) AS adj_volume,
                true AS adj_is_exact
            FROM factored f {joined}
        )
        """
