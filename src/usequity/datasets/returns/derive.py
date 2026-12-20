"""Daily returns from the bars and the adjustment factors, and delisting returns.

A return runs from the security's previous bar to this one: the previous
bar under any of its tickers (a rename does not restart it), and when two of
its tickers traded that day, the one under this bar's ticker. A ticker no
interval covers is its own security. Every factor row is due on the
security's first bar on or after its ex-date, and the rows due on one bar
are multiplied. With ``pf``, ``sf`` and ``df`` their price, share and
dividend factors and ``P`` the closes:

    ret  = P / (P_prev * pf) - df
    retx = P / (P_prev * sf) - 1

A dividend's factor is ``(B - D) / B`` with ``B`` the previous close in
post-split shares, so ``ret`` is CRSP's ``(P + D) / P_prev - 1`` with ``P``
and ``D`` in post-split shares; a spin-off's share of the value is in ``pf``,
so it counts in ``ret`` and not ``retx``. A dividend the factors left out
(no previous close, or more than it) is left out here too.

The delisting return sits on a delisted security's last bar, so a security
has at most one. Its value, first that applies:

1. an Alpaca cash or stock merger of the last ticker from three days before
   the last bar to ``MERGER_DAYS`` after the delisting: the cash, plus the
   shares at the acquirer's first close on or after the merger day (within
   ``ACQUIRER_DAYS``); an acquirer with no close leaves it missing;
2. an Alpaca worthless removal in the same window: nothing;
3. a merger whose target filed no 425 around it (so no stock part is
   known), a SPAC liquidation, or an exchange-traded fund or note (``FUNDS``)
   closing: the last close, flagged estimated. E1: a cash merger's last
   close is within 2% of its price 94% of the time; a SPAC returns its trust
   and a fund its net asset value, both near the last close;
4. anything else: missing, flagged.

The ``continues`` reason's successor is not a value: it is another security
of the same CIK and type, which for a fund trust is a different fund (PASS
to EDZ) and for a stock may be a class at another ratio. Valued 1:1, only
307 of 1,087 came within 10% on the clone (2026-12-09).
"""

from __future__ import annotations

from datetime import timedelta

import polars as pl

from usequity.datasets.returns.spec import (
    DELISTING_RETURN_ESTIMATED,
    DELISTING_RETURN_MISSING,
    SPLIT_INFERRED,
    STALE_PREV,
    SUSPECTED_BAD_PRINT,
    SUSPECTED_REVERSE_MERGER,
    SUSPECTED_UNRECORDED_SPLIT,
)
from usequity.intervals import attach

SCHEMA = {
    "trade_date": pl.Date,
    "symbol": pl.String,
    "prev_date": pl.Date,
    "ret": pl.Float64,
    "retx": pl.Float64,
    "delisting_return": pl.Float64,
    "delisting_basis": pl.String,
    "flags": pl.List(pl.String),
}
#: How long after the delisting an Alpaca merger may take effect.
MERGER_DAYS = timedelta(days=30)
#: How long before the last bar it may (Alpaca dates some on the last trading day).
MERGER_BEFORE = timedelta(days=3)
#: How long after the merger day the acquirer's first close may come.
ACQUIRER_DAYS = 10
#: Exchange-traded funds and notes, which close at about their last price.
FUNDS = ("ETF", "ETN", "ETS", "ETV")
#: The window around the delisting in which a 425 by the target means a stock part.
FILED_BEFORE, FILED_AFTER = timedelta(days=365), timedelta(days=90)
ESTIMATED_REASONS = ("spac_liquidation",)
#: Bars without a trade before a bar after which its previous close is too old (measured
#: 2026-12-09: before a jump over 10x there are either 0-4 such bars or 20 and more).
STALE_BARS = 20
#: A bar's close this many times the previous one (either way), split-adjusted, is a jump.
JUMP = 10.0
#: A jump the next bar takes back to within this share of it, in logs, is a bad print.
BOUNCE = 0.25
#: How near a jump a change of the security's name or ticker marks a reverse merger.
RENAMED_DAYS = 5
#: The adj_factors flags a bar a factor is due on carries.
CARRIED = (SPLIT_INFERRED, SUSPECTED_UNRECORDED_SPLIT)
_NO_FLAGS = pl.lit([], dtype=pl.List(pl.String))
#: Whose return chain a bar is on: its security, else its own ticker.
OWNER: pl.Expr = pl.coalesce(pl.col("security_id"), pl.lit("ticker:") + pl.col("symbol"))


def _owned(frame: pl.DataFrame, history: pl.DataFrame, time: str) -> pl.DataFrame:
    return attach(frame, history, time).with_columns(OWNER.alias("_entity"))


def chain(bars: pl.DataFrame, factors: pl.DataFrame, history: pl.DataFrame) -> pl.DataFrame:
    """``trade_date``, ``symbol``, ``security_id``, ``close``, ``prev_date``, ``ret``, ``retx``.

    *bars* has ``symbol``, ``trade_date``, ``close`` and may have ``volume``; *factors* is
    ``adj_factors``. ``_flags`` lists what empties or marks a return: ``stale_prev`` where
    :data:`STALE_BARS` or more bars without a trade come right before the bar, a bad print
    (:data:`JUMP`, :data:`BOUNCE`) on it and the bar after, and the flags of
    :data:`CARRIED` of the factors due on it.
    """
    volume = pl.col("volume").fill_null(0) > 0 if "volume" in bars.columns else pl.lit(True)
    owned = _owned(
        bars.select("symbol", "trade_date", "close", volume.alias("_traded")), history, "trade_date"
    )
    traded = pl.col("_traded")
    run = traded.cast(pl.Int32).cum_sum().over("_entity")
    idle = (~traded).cast(pl.Int32).cum_sum().over("_entity", run)
    days = (
        owned.group_by("_entity", "trade_date")
        .agg(traded.any())
        .sort("_entity", "trade_date")
        .with_columns(pl.col("trade_date").shift(1).over("_entity").alias("prev_date"))
        .with_columns(run.alias("_run"))
        .with_columns(idle.alias("_idle"))
        .with_columns(
            (pl.col("_idle").shift(1).over("_entity").fill_null(0) >= STALE_BARS).alias("_stale")
        )
        .drop("_traded", "_run", "_idle")
    )
    earlier = owned.select(
        "_entity",
        pl.col("trade_date").alias("prev_date"),
        pl.col("symbol").alias("_prev_symbol"),
        pl.col("close").alias("_prev_close"),
    )
    rows = (
        owned.with_row_index("_row")
        .join(days, on=["_entity", "trade_date"], how="left")
        .join(earlier, on=["_entity", "prev_date"], how="left")
        .sort("_row", pl.col("_prev_symbol") != pl.col("symbol"), "_prev_symbol", nulls_last=True)
        .unique("_row", keep="first", maintain_order=True)
    )
    due = _due(factors, days.select("_entity", "trade_date"), history)
    rows = rows.join(due, on=["_entity", "trade_date"], how="left").with_columns(
        pl.col("_pf").fill_null(1.0),
        pl.col("_sf").fill_null(1.0),
        pl.col("_df").fill_null(1.0),
        pl.col("_carried").fill_null(_NO_FLAGS),
    )
    prev = pl.col("_prev_close")
    priced = prev.is_not_null() & (prev > 0)
    rows = rows.with_columns(
        pl.when(priced).then(pl.col("close") / (prev * pl.col("_sf"))).alias("_x"),
        (priced & pl.col("_stale")).alias("_stale"),
        pl.col("_carried").list.contains(SPLIT_INFERRED).alias("_inferred"),
    )
    rows = _bad_prints(rows)
    flags = pl.concat_list(
        pl.when(pl.col("_stale")).then(pl.lit([STALE_PREV])).otherwise(_NO_FLAGS),
        pl.when(pl.col("_bad")).then(pl.lit([SUSPECTED_BAD_PRINT])).otherwise(_NO_FLAGS),
        pl.col("_carried"),
    )
    fresh = priced & ~pl.col("_stale") & ~pl.col("_bad") & ~pl.col("_inferred")
    return rows.select(
        "trade_date",
        "symbol",
        "security_id",
        "close",
        "_entity",
        "_x",
        pl.when(priced).then(pl.col("prev_date")).alias("prev_date"),
        pl.when(fresh).then(pl.col("close") / (prev * pl.col("_pf")) - pl.col("_df")).alias("ret"),
        pl.when(fresh).then(pl.col("_x") - 1).alias("retx"),
        flags.alias("_flags"),
    )


def _jump(x: pl.Expr) -> pl.Expr:
    return x.log().abs() >= pl.lit(JUMP).log()


def _bad_prints(rows: pl.DataFrame) -> pl.DataFrame:
    """*rows* with ``_bad`` on each bar of a bad print: a jump and the bar after that undoes it.

    ``_x`` is a bar's close over the previous one, split-adjusted. A bar whose
    ``_x`` is a jump (:data:`JUMP`) and whose next bar brings the close back to
    within :data:`BOUNCE` of the jump, in logs, is one; a bar a split is
    inferred on is not. Measured 2026-12-19: of the 602 tenfold returns, 43
    are bad prints, 36 of them on warrants (mostly sub-penny SPAC warrants in
    late 2022).
    """
    order = rows.with_row_index("_order").sort("_entity", "trade_date", "_order")
    x = pl.col("_x")
    after = x.shift(-1).over("_entity")
    start = (
        _jump(x) & ~pl.col("_inferred") & ((x * after).log().abs() < BOUNCE * x.log().abs())
    ).fill_null(False)
    return (
        order.with_columns(start.alias("_bad"))
        .with_columns((pl.col("_bad") | pl.col("_bad").shift(1).over("_entity")).fill_null(False))
        .sort("_order")
        .drop("_order")
    )


def _due(factors: pl.DataFrame, days: pl.DataFrame, history: pl.DataFrame) -> pl.DataFrame:
    """``_entity``, ``trade_date`` and the products of the factor rows due on that bar."""
    schema = {
        "_entity": pl.String,
        "trade_date": pl.Date,
        "_pf": pl.Float64,
        "_sf": pl.Float64,
        "_df": pl.Float64,
        "_carried": pl.List(pl.String),
    }
    if factors.is_empty():
        return pl.DataFrame(schema=schema)
    owned = _owned(factors, history, "ex_date").sort("_entity", "ex_date")
    return (
        owned.join_asof(
            days.sort("_entity", "trade_date").with_columns(pl.col("trade_date").alias("_bar")),
            left_on="ex_date",
            right_on="_bar",
            by="_entity",
            strategy="forward",
            check_sortedness=False,
        )
        .filter(pl.col("trade_date").is_not_null())
        .group_by("_entity", "trade_date")
        .agg(
            pl.col("price_factor").product().alias("_pf"),
            pl.col("share_factor").product().alias("_sf"),
            pl.col("dividend_factor").product().alias("_df"),
            pl.col("flags")
            .list.explode(keep_nulls=False, empty_as_null=False)
            .unique()
            .sort()
            .alias("_carried"),
        )
        .with_columns(pl.col("_carried").list.filter(pl.element().is_in(CARRIED)))
        .select(list(schema))
        .cast(schema)  # type: ignore[arg-type]
    )


def delisting_returns(
    rows: pl.DataFrame,
    events: pl.DataFrame,
    actions: pl.DataFrame,
    filings: pl.DataFrame,
    types: pl.DataFrame,
) -> pl.DataFrame:
    """``trade_date``, ``symbol``, ``delisting_return``, ``delisting_basis``, ``flags`` of last bars.

    *rows* is :func:`chain`'s output, *events* ``security_events``, *actions*
    ``corporate_actions``, *filings* the ``cik``, ``form``, ``filed`` of 425s
    and *types* ``security_id`` and ``asset_type`` from ``securities``.
    """
    schema = {
        "trade_date": pl.Date,
        "symbol": pl.String,
        "delisting_return": pl.Float64,
        "delisting_basis": pl.String,
        "flags": pl.List(pl.String),
    }
    gone = events.filter(pl.col("event_type") == "delisting", pl.col("last_trade").is_not_null())
    last = (
        rows.filter(pl.col("security_id").is_not_null())
        .join(
            gone.select(
                "security_id",
                pl.col("last_trade").alias("trade_date"),
                pl.col("event_date").alias("_delisted"),
                pl.col("symbol").alias("_last_symbol"),
                "reason",
                "cik",
            ),
            on=["security_id", "trade_date"],
        )
        .sort("security_id", pl.col("symbol") != pl.col("_last_symbol"), "symbol")
        .unique("security_id", keep="first")
        .filter(pl.col("close") > 0)
    )
    if last.is_empty():
        return pl.DataFrame(schema=schema)
    terms = _terms(last, actions, rows)
    stock_part = _filed_425(last, filings)
    found = (
        last.join(terms, on="security_id", how="left")
        .join(stock_part, on="security_id", how="left")
        .join(
            types.select("security_id", "asset_type").unique("security_id"),
            on="security_id",
            how="left",
        )
        .with_columns(pl.col("_has_425").fill_null(False))
    )
    cash_like = (pl.col("reason") == "merger") & ~pl.col("_has_425")
    estimated = (
        cash_like
        | pl.col("reason").is_in(ESTIMATED_REASONS)
        | pl.col("asset_type").is_in(FUNDS).fill_null(False)
    )
    basis = (
        pl.when(pl.col("_basis").is_not_null())
        .then(pl.col("_basis"))
        .when(estimated)
        .then(pl.lit("last_close"))
    )
    value = (
        pl.when(pl.col("_basis").is_not_null())
        .then(pl.col("_value"))
        .when(estimated)
        .then(pl.col("close"))
    )
    result = found.with_columns(basis.alias("delisting_basis"), value.alias("_v")).with_columns(
        (pl.col("_v") / pl.col("close") - 1).alias("delisting_return")
    )
    flags = (
        pl.when(pl.col("delisting_return").is_null())
        .then(pl.lit([DELISTING_RETURN_MISSING]))
        .when(pl.col("delisting_basis") == "last_close")
        .then(pl.lit([DELISTING_RETURN_ESTIMATED]))
        .otherwise(pl.lit([], dtype=pl.List(pl.String)))
    )
    return (
        result.with_columns(flags.alias("flags")).select(list(schema)).cast(schema)  # type: ignore[arg-type]
    )


def _terms(last: pl.DataFrame, actions: pl.DataFrame, rows: pl.DataFrame) -> pl.DataFrame:
    """``security_id``, ``_basis``, ``_value`` from the first Alpaca merger or worthless removal."""
    schema = {"security_id": pl.String, "_basis": pl.String, "_value": pl.Float64}
    wanted = actions.filter(
        pl.col("action_type").is_in(["cash_merger", "stock_merger", "worthless"])
    )
    if wanted.is_empty():
        return pl.DataFrame(schema=schema)
    keys = pl.concat(
        [
            last.select(
                "security_id", pl.col("symbol").alias("_ticker"), "trade_date", "_delisted"
            ),
            last.select(
                "security_id", pl.col("_last_symbol").alias("_ticker"), "trade_date", "_delisted"
            ).drop_nulls("_ticker"),
        ]
    ).unique()
    matched = (
        keys.join(wanted, left_on="_ticker", right_on="symbol")
        .filter(
            pl.col("ex_date") >= pl.col("trade_date") - MERGER_BEFORE,
            pl.col("ex_date") <= pl.col("_delisted") + MERGER_DAYS,
        )
        .sort("security_id", pl.col("action_type") == "worthless", "ex_date", "action_type", "seq")
        .unique("security_id", keep="first")
    )
    closes = (
        rows.select(
            pl.col("symbol").alias("new_symbol"), pl.col("trade_date").alias("_on"), "close"
        )
        .drop_nulls()
        .sort("new_symbol", "_on")
    )
    priced = matched.sort("new_symbol", "ex_date").join_asof(
        closes,
        left_on="ex_date",
        right_on="_on",
        by="new_symbol",
        strategy="forward",
        tolerance=f"{ACQUIRER_DAYS}d",
        check_sortedness=False,
    )
    cash = pl.col("cash").fill_null(0.0)
    value = (
        pl.when(pl.col("action_type") == "cash_merger")
        .then(pl.col("cash"))
        .when(pl.col("action_type") == "stock_merger")
        .then(pl.col("new_shares") * pl.col("close") + cash)
        .otherwise(pl.lit(0.0))
    )
    return priced.select(
        "security_id", pl.col("action_type").alias("_basis"), value.alias("_value")
    ).cast(schema)  # type: ignore[arg-type]


def _filed_425(last: pl.DataFrame, filings: pl.DataFrame) -> pl.DataFrame:
    """``security_id`` and ``_has_425`` for targets that filed a 425 around their delisting."""
    return (
        last.filter(pl.col("cik").is_not_null())
        .select("security_id", "cik", "_delisted")
        .join(filings.filter(pl.col("form") == "425").select("cik", "filed"), on="cik")
        .filter(
            pl.col("filed") >= pl.col("_delisted") - FILED_BEFORE,
            pl.col("filed") <= pl.col("_delisted") + FILED_AFTER,
        )
        .select("security_id", pl.lit(True).alias("_has_425"))
        .unique()
    )


def _reverse_mergers(rows: pl.DataFrame, history: pl.DataFrame) -> pl.DataFrame:
    """*rows* (:func:`chain`) with ``suspected_reverse_merger`` on jumps beside a change of name.

    A jump (:data:`JUMP`) no split explains, that is no bad print, within
    :data:`RENAMED_DAYS` of a day the security's name or ticker changed in
    *history*. Only marked: whether the listing is still the same company is
    a judgement no rule makes.
    """
    if "name" not in history.columns or history.is_empty():
        return rows
    named = history.select("security_id", "symbol", "name", "start_date").sort(
        "security_id", "start_date"
    )
    changes = named.filter(
        (pl.col("name") != pl.col("name").shift(1).over("security_id"))
        | (pl.col("symbol") != pl.col("symbol").shift(1).over("security_id"))
    ).select("security_id", pl.col("start_date").alias("_changed"))
    marked = pl.col("_flags").list.contains(SUSPECTED_BAD_PRINT) | pl.col("_flags").list.contains(
        SPLIT_INFERRED
    )
    jumps = rows.filter(
        pl.col("security_id").is_not_null() & _jump(pl.col("_x")).fill_null(False) & ~marked
    ).select("security_id", "trade_date")
    near = (
        jumps.join(changes, on="security_id")
        .filter((pl.col("_changed") - pl.col("trade_date")).dt.total_days().abs() <= RENAMED_DAYS)
        .select("security_id", "trade_date", pl.lit(True).alias("_merged"))
        .unique()
    )
    return (
        rows.join(near, on=["security_id", "trade_date"], how="left", maintain_order="left")
        .with_columns(
            pl.when(pl.col("_merged").fill_null(False))
            .then(pl.col("_flags").list.concat(pl.lit([SUSPECTED_REVERSE_MERGER])))
            .otherwise(pl.col("_flags"))
            .alias("_flags")
        )
        .drop("_merged")
    )


def derive(
    bars: pl.DataFrame,
    factors: pl.DataFrame,
    history: pl.DataFrame,
    events: pl.DataFrame,
    actions: pl.DataFrame,
    filings: pl.DataFrame,
    types: pl.DataFrame,
) -> pl.DataFrame:
    """``returns``: one row per row of *bars*, with delisting returns on last bars."""
    if bars.is_empty():
        return pl.DataFrame(schema=SCHEMA)
    rows = _reverse_mergers(chain(bars, factors, history), history)
    ends = delisting_returns(rows, events, actions, filings, types)
    return (
        rows.join(ends, on=["trade_date", "symbol"], how="left")
        .with_columns(pl.col("flags").fill_null(_NO_FLAGS))
        .with_columns(pl.col("_flags").list.concat("flags").alias("flags"))
        .select(list(SCHEMA))
        .cast(SCHEMA)  # type: ignore[arg-type]
        .sort("trade_date", "symbol")
    )
