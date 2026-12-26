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

# Both issuers distributed shares immediately BEFORE a 1-for-3 reverse split.
# The closing prices used to value a spin-off are per surviving parent share.
_DISTRIBUTIONS = (
    # https://www.sec.gov/Archives/edgar/data/29669/000119312516728598/d452105dex991.htm
    ("RRD", date(2016, 10, 3), {"DFIN": 3 / 8, "LKSD": 3 / 8}),
    # https://www.sec.gov/Archives/edgar/data/1585689/000119312516784419/d293689dex991.htm
    ("HLT", date(2017, 1, 4), {"PK": 6 / 10, "HGV": 3 / 10}),
)


def distributions(actions: pl.DataFrame) -> pl.DataFrame:
    """Supply missing spin-off terms only alongside the matching consolidation."""
    additions = []
    for symbol, day, terms in _DISTRIBUTIONS:
        rows = actions.filter(pl.col("symbol") == symbol, pl.col("ex_date") == day)
        if rows.filter(
            pl.col("action_type") == "reverse_split",
            pl.col("split_from") == 3 * pl.col("split_to"),
        ).is_empty():
            continue
        spins = rows.filter(pl.col("action_type") == "spin_off")
        seq = 0 if spins.is_empty() else spins["seq"].max() + 1
        for child, units in terms.items():
            reported = spins.filter(pl.col("new_symbol") == child)
            if reported.height:
                if reported["new_shares"].to_list() != [units]:
                    raise ValueError(f"Conflicting {symbol} distribution of {child} on {day}")
                continue
            additions.append(
                dict(
                    symbol=symbol,
                    ex_date=day,
                    seq=seq,
                    action_type="spin_off",
                    kind="spin_off",
                    source="sec",
                    new_symbol=child,
                    new_shares=units,
                )
            )
            seq += 1
    if not additions:
        return actions
    return pl.concat([actions, pl.DataFrame(additions, schema=actions.schema)]).sort(
        "ex_date", "symbol", "action_type", "seq"
    )


def net_reverse_splits(shares: pl.DataFrame) -> pl.DataFrame:
    """Use the net change when a forward distribution follows a consolidation.

    DropCar's 1-for-10 consolidation was followed immediately by one bonus
    share per share. Both terms are preserved in corporate_actions.
    https://www.sec.gov/Archives/edgar/data/1086745/000149315223038731/formdef14a.htm
    """
    ayro = (
        (pl.col("symbol") == "AYRO")
        & (pl.col("ex_date") == date(2020, 5, 29))
        & (pl.col("source") == "massive")
        & (pl.col("action_type") == "reverse_split")
    )
    ratio = pl.col("split_from") / pl.col("split_to")
    if set(shares.filter(ayro).select(ratio).to_series()) == {5, 10}:
        shares = shares.filter(~(ayro & (ratio == 10)).fill_null(False))
    # COSCIENS' 1-for-150 immediately followed by 50-for-1. Retain the
    # source reports as filed, and price the continuing shares at 1-for-3.
    # https://www.sec.gov/Archives/edgar/data/1113423/000149315226032085/form6-k.htm
    cscif = (pl.col("symbol") == "CSCIF") & (pl.col("ex_date") == date(2026, 7, 7))
    gross = cscif & (pl.col("source") == "massive") & (ratio == 150)
    if shares.filter(gross).is_empty():
        return shares
    return shares.filter(~(cscif & (ratio == 1 / 50)).fill_null(False)).with_columns(
        pl.when(gross)
        .then(3 * pl.col("split_to"))
        .otherwise(pl.col("split_from"))
        .alias("split_from")
    )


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
    """Apply the notices once to the complete numbered action set, preserving vendor splits."""
    actions = distributions(actions)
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


def share_owners(actions: pl.DataFrame, history: pl.DataFrame) -> pl.DataFrame:
    """Resolve the reported class on the effective trading day, including ticker reuse.

    The raw BTX split history includes three distinct owners. A filing
    under the current BlackRock class would change the fund's first return.
    """
    if not {"source", "split_from", "split_to", "action_type", "symbol"} <= set(actions.columns):
        return actions
    rules = [
        # SEC 0001140361-21-011095 and 0001140361-22-041399.
        (date(2021, 3, 26), ("NTN", "BIGZ", "BTX"), 2, "BTX", "BBG001S74KP5"),
        (date(2022, 10, 17), ("BTX", "BIGZ", "ERNA"), 20, "ERNA", "BBG001S74KP5"),
        # SEC 0001654954-25-013902. The note was not an ADS.
        (date(2025, 12, 12), ("ARBKL", "ARBK"), 216, "ARBK", "BBG0127RP1C4"),
        (date(2016, 6, 17), ("BTX", "BIGZ", "NTN"), 100, "NTN", "BBG001S74KP5"),
        # The reused SONN ticker no longer names Chanticleer's class.
        # SEC 0001493152-17-005587 and 0001493152-20-005741.
        (date(2017, 5, 19), ("SONN", "HOTR"), 10, "HOTR", "BBG001SJ3JN5"),
        (date(2020, 4, 2), ("BURG", "SONN"), 26, "SONN", "BBG001SJ3JN5"),
        # ALR and VANI were subsequently assigned to these issuers.
        (date(2019, 10, 1), ("FVE", "ALR"), 10, "FVE", "BBG001SC4JB2"),
        (date(2020, 1, 6), ("VANI", "EYES"), 8, "EYES", "BBG002ZQP3J5"),
        (date(2022, 8, 19), ("VANI", "EYES"), 3, "EYES", "BBG002ZQP3J5"),
        # The WISeKey ADS underwent consolidation, not the temporary line.
        # SEC 0001193805-24-000652.
        (date(2023, 7, 5), ("WKEYV", "WKEY"), 2.5, "WKEY", "BBG00KXN90C5"),
    ]
    symbol = pl.col("symbol")
    for day, former, multiple, target, sid in rules:
        if (
            history.filter(
                pl.col("security_id") == sid,
                pl.col("symbol") == target,
                pl.col("start_date").is_null() | (pl.col("start_date") <= day),
                pl.col("end_date").is_null() | (pl.col("end_date") >= day),
            ).height
            != 1
        ):
            continue
        matched = (
            pl.col("symbol").is_in(former)
            & (pl.col("ex_date") == day)
            & (pl.col("action_type") == "reverse_split")
            & (pl.col("split_from") == multiple * pl.col("split_to"))
        )
        symbol = pl.when(matched).then(pl.lit(target)).otherwise(symbol)
    return actions.with_columns(symbol.alias("symbol"))
