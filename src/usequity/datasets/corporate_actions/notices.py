"""Exchange terms for actions whose simultaneous legs obscure the price check."""

from datetime import date

import polars as pl

# Nasdaq ECA2026-839, corroborated by the issuer's 8-K (0001193125-26-478423).
# https://www.nasdaqtrader.com/TraderNews.aspx?id=ECA2026-839
# The special distribution is per OLD share. The lake quotes cash per ex-date
# share. The non-transferable contingent right has no quoted price here.
EX_DATE = date(2026, 11, 23)
OLD = "RLYB"
NEW = "AVZO"
RATIO = 2.0
CASH = 13.90
SOURCE = "nasdaq"


def leg() -> pl.Expr:
    return (pl.col("ex_date") == EX_DATE) & pl.col("symbol").is_in([OLD, NEW])


def _linked(history: pl.DataFrame) -> bool:
    def owners(symbol: str, day: date):
        return (
            history.filter(
                pl.col("symbol") == symbol,
                pl.col("start_date").is_null() | (pl.col("start_date") <= day),
                pl.col("end_date").is_null() | (pl.col("end_date") >= day),
            )["security_id"]
            .drop_nulls()
            .to_list()
        )

    if history.is_empty():
        return False
    before = owners(OLD, date(2026, 11, 20))
    return len(before) == 1 and before == owners(NEW, EX_DATE)


def supplement(actions: pl.DataFrame, history: pl.DataFrame) -> pl.DataFrame:
    """Apply the notice once to the complete numbered action set, preserving vendor splits."""
    if not _linked(history):
        return actions
    related = actions.filter(leg())
    splits = related.filter(
        pl.col("action_type").is_in(["split", "reverse_split", "stock_dividend"])
    )
    if any(
        not a or not b or a != RATIO * b
        for a, b in splits.select("split_from", "split_to").iter_rows()
    ):
        raise ValueError("Conflicting split for Nasdaq ECA2026-839")
    cash = leg() & (pl.col("action_type") == "cash_dividend")
    payments = related.filter(cash)
    if any(
        currency != "USD" or paid not in (CASH, CASH * RATIO)
        for currency, paid in payments.select("currency", "cash").iter_rows()
    ):
        raise ValueError("Conflicting distribution for Nasdaq ECA2026-839")
    common = dict(symbol=NEW, ex_date=EX_DATE, source=SOURCE, seq=0)
    rows = [
        dict(
            **common, action_type="cash_dividend", kind="special", currency="USD", cash=CASH * RATIO
        )
    ]
    if splits.is_empty():
        rows.append(
            dict(
                **common,
                action_type="reverse_split",
                kind="reverse_split",
                split_from=RATIO,
                split_to=1.0,
            )
        )
    return pl.concat([actions.filter(~cash), pl.DataFrame(rows, schema=actions.schema)]).sort(
        "ex_date", "symbol", "action_type", "seq"
    )


def confirmed(actions: pl.DataFrame, history: pl.DataFrame) -> bool:
    """Only the verified notice can override a split contradicted by unadjusted closes."""
    if not {"source", "cash", "currency", "split_from", "split_to"} <= set(actions.columns):
        return False
    related = actions.filter(leg())
    payment = related.filter(pl.col("action_type") == "cash_dividend")
    if payment.height != 1 or payment.select("symbol", "source", "currency", "cash").row(0) != (
        NEW,
        SOURCE,
        "USD",
        CASH * RATIO,
    ):
        return False
    splits = related.filter(pl.col("action_type") == "reverse_split")
    return (
        not splits.is_empty()
        and all(
            a and b and a == RATIO * b
            for a, b in splits.select("split_from", "split_to").iter_rows()
        )
        and _linked(history)
    )
