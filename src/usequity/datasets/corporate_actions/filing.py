"""Which company a dividend belongs to when its ticker has had two.

Massive files a dividend under a ticker without saying whose it was. Most
often that is the ticker the payer uses now, so
:func:`~usequity.datasets.corporate_actions.source.tickers_on` moves it to the
one the payer used on the ex-date (GEN's 2020 dividends to NLOK). But a ticker
reused since keeps its former holder's dividends too: L3 Technologies' are
under LLL, which JX Luxventure took in 2021, and moving those would pay them on
JX's shares, then KBSF. The identity intervals cannot tell, because a former
holder may have none.

The bars and Alpaca can. A move stands when the filed ticker did not trade by
the ex-date, and falls when it did and the other did not. When both traded,
Alpaca decides: it files under the ticker of the day, and names the ticker of
the day SEC's fails-to-deliver files give the same CUSIP in 97% of cases. One
it lists under both was paid on both (CWEN and CWEN.A) and is kept under both.
Measured 2016-2026 (2026-12-25): 5,727 dividends moved, 1,097 of them off a
ticker that was trading; Alpaca puts 691 of those on the filed ticker alone,
271 on the other alone and 58 on both.
"""

from __future__ import annotations

import polars as pl

#: How long before the ex-date a ticker's last bar with volume may be for it to be trading
#: then. Measured on the dividends Alpaca keeps on the filed ticker: thin ones had volume
#: within 26 days, retired tickers none for 98 days or more.
TRADED_WITHIN = "30d"
#: How far two sources' cash for one dividend may differ: a share of it, and rounding.
CASH_SHARE, CASH_ROUNDING = 0.01, 0.0006

WITNESS = {"symbol": pl.String, "ex_date": pl.Date, "cash": pl.Float64}


def traded(events: pl.DataFrame, bars: pl.DataFrame, column: str) -> pl.Series:
    """Whether the ticker in *column* has a bar in the 30 days up to each event's ``ex_date``."""
    days = bars.select(pl.col("symbol").alias(column), pl.col("trade_date")).sort("trade_date")
    found = (
        events.select(column, "ex_date")
        .with_row_index("_row")
        .sort("ex_date")
        .join_asof(
            days,
            left_on="ex_date",
            right_on="trade_date",
            by=column,
            strategy="backward",
            tolerance=TRADED_WITHIN,
            check_sortedness=False,
        )
        .sort("_row")
    )
    return found["trade_date"].is_not_null()


def contested(moved: pl.DataFrame, bars: pl.DataFrame) -> pl.DataFrame:
    """The rows of *moved* whose filed ticker and new ticker both traded."""
    return moved.filter(traded(moved, bars, "vendor_symbol") & traded(moved, bars, "symbol"))


def settle(moved: pl.DataFrame, bars: pl.DataFrame, witness: pl.DataFrame) -> pl.DataFrame:
    """*moved* with ``symbol`` put back to ``vendor_symbol`` where the move was wrong.

    *moved* holds dividends whose ``symbol`` differs from ``vendor_symbol``.
    *witness* is Alpaca's dividends (:data:`WITNESS`), empty when it was not
    asked. One it lists under both tickers is returned under both. One it
    lists under neither follows the pair's other dividends when they all
    agree, and otherwise stays as filed.
    """
    if moved.is_empty():
        return moved
    pair = ["vendor_symbol", "symbol"]
    rows = moved.with_columns(
        _filed=traded(moved, bars, "vendor_symbol"), _other=traded(moved, bars, "symbol")
    )
    rows = rows.with_columns(
        _on_filed=_listed(rows, witness, "vendor_symbol"),
        _on_other=_listed(rows, witness, "symbol"),
    )
    both = pl.col("_filed") & pl.col("_other")
    # True: Alpaca lists it only under the new ticker. False: only under the filed one.
    verdict = pl.when(both & (pl.col("_on_filed") != pl.col("_on_other"))).then(pl.col("_on_other"))
    rows = rows.with_columns(_verdict=verdict)
    agreed = pl.col("_verdict").all(ignore_nulls=True) & pl.col("_verdict").is_not_null().any()
    moves = (
        pl.when(~pl.col("_filed"))
        .then(True)
        .when(~pl.col("_other"))
        .then(False)
        .otherwise(pl.coalesce("_verdict", agreed.over(pair)))
    )
    shared = both & pl.col("_on_filed") & pl.col("_on_other")
    as_filed = pl.col("vendor_symbol").alias("symbol")
    rows = rows.with_columns(_moves=moves, _shared=shared)
    return pl.concat(
        [
            rows.filter(pl.col("_moves") | pl.col("_shared")),
            rows.filter(~pl.col("_moves") | pl.col("_shared")).with_columns(as_filed),
        ]
    ).select(moved.columns)


def _listed(rows: pl.DataFrame, witness: pl.DataFrame, column: str) -> pl.Series:
    """Whether *witness* has each row's dividend under the ticker in *column*."""
    near = (pl.col("cash") - pl.col("_cash")).abs() <= CASH_SHARE * pl.col("cash") + CASH_ROUNDING
    hits = (
        rows.select(column, "ex_date", "cash")
        .with_row_index("_row")
        .join(
            witness.select(
                pl.col("symbol").alias(column), "ex_date", pl.col("cash").alias("_cash")
            ),
            on=[column, "ex_date"],
        )
        .filter(near)["_row"]
        .unique()
    )
    return pl.Series(range(rows.height), dtype=pl.UInt32).is_in(hits.implode())
