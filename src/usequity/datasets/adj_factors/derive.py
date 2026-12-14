"""Adjustment factors from corporate actions and the raw closes around them.

Each row is what one ex-date does to every earlier price of the security. A
split, reverse split or stock dividend that turns one share into four
multiplies earlier prices by 1/4 (``share_factor`` and ``price_factor``), and
earlier volumes by 4. A cash dividend multiplies earlier prices by
``(previous close - cash) / previous close``; the previous close is put into
post-split terms when the same day also splits, because the cash amount is
per share as of the ex-date. Only USD dividends move the factor. One whose
previous close is missing, or that exceeds it, is left out and flagged.

A spin-off is a distribution too, valued on the ex-date itself: a share is
then worth its close plus ``new_shares`` times the new ticker's close, so
earlier prices are multiplied by ``close / (close + new_shares * new close)``.
Both prices are from the same moment, so no market move between two days
enters the factor (the new ticker's when-issued price before the ex-date is
not in the lake). The new ticker's first close within ``SPIN_OFF_PRICE_DAYS``
stands in when it starts late. A spin-off moves ``price_factor`` and not
``share_factor``, because the number of shares does not change. One without
both prices is left out and flagged.

Massive's (or a watchlist source's) splits count. An Alpaca split, reverse split or stock
dividend counts only where Massive has none (``cross_check`` is
``alpaca_only``), and then only when the ex-date close against the previous
close shows it, or when the ratio is under ``SPLIT_VISIBLE`` and too small to
see in prices. The closes show a split when their move is nearer its ratio
than no change, on a log scale: a penny stock can move 40% past the ratio on
the day, so a tolerance around the ratio flags real splits. Any other split
of a visible ratio the closes do not show is left out and flagged too: the
bars are not in pre-split shares, so it would only put its ratio into that
day's return. Measured 2016-2026 (2026-12-09): of the reverse splits only
Alpaca reports, 80 show in the prices and 62 do not. Of the 33 other splits
the closes do not show, 26 Massive alone reports, among them TotalEnergies'
scrip dividends as 1:74 to 1:92 splits and 1:1000 to 1:5000 ones of flat
penny stocks (returns of 74x to 5009x), and 7 both report, whose bars are
already restated (Badger Meter's 2016 2:1).

Mergers, rights and worthless removals change no earlier price and are left
out; delisting returns use them.

The previous close is the security's, not the ticker's: on the first day
under a new ticker it is the last close under the old one, and a close of
another security that used the ticker earlier is never taken.
"""

from __future__ import annotations

import polars as pl

from usequity.datasets.adj_factors.spec import (
    DIVIDEND_EXCEEDS_PRICE,
    MISSING_PRIOR_CLOSE,
    MISSING_SPIN_OFF_PRICE,
    SPLIT_NOT_IN_PRICES,
)
from usequity.datasets.corporate_actions.spec import CHECKER, SHARE_ACTIONS
from usequity.intervals import attach

SCHEMA = {
    "ex_date": pl.Date,
    "symbol": pl.String,
    "price_factor": pl.Float64,
    "share_factor": pl.Float64,
    "dividend_factor": pl.Float64,
    "flags": pl.List(pl.String),
}
#: How long after the ex-date the new ticker's first close may come.
SPIN_OFF_PRICE_DAYS = 7
#: A split ratio (either way) from which the closes around it show it.
SPLIT_VISIBLE = 1.5
_NO_FLAG: pl.Expr = pl.lit([], dtype=pl.List(pl.String))


_HISTORY = {
    "symbol": pl.String,
    "start_date": pl.Date,
    "end_date": pl.Date,
    "security_id": pl.String,
}


def _lookups(events: pl.DataFrame, history: pl.DataFrame) -> pl.DataFrame:
    """Where each event's previous close is looked for.

    ``_event``, ``symbol``, ``start_date``, ``_look`` (the last day it may be
    from) and ``_known`` (whether the event's security is known): every ticker
    the security had, inside that ticker's interval, else the event's own ticker.
    """
    eve = pl.col("ex_date") - pl.duration(days=1)
    known = (
        events.filter(pl.col("security_id").is_not_null())
        .select("_event", "security_id", "ex_date")
        .join(history.select("security_id", "symbol", "start_date", "end_date"), on="security_id")
        .select(
            "_event",
            "symbol",
            "start_date",
            pl.min_horizontal(eve, "end_date").alias("_look"),
            pl.lit(True).alias("_known"),
        )
    )
    unknown = events.filter(pl.col("security_id").is_null()).select(
        "_event",
        "symbol",
        pl.lit(None, dtype=pl.Date).alias("start_date"),
        eve.alias("_look"),
        pl.lit(False).alias("_known"),
    )
    return pl.concat([known, unknown])


def _prior_closes(events: pl.DataFrame, bars: pl.DataFrame, history: pl.DataFrame) -> pl.DataFrame:
    """``_event`` and ``prev_close``: the last close of each event's security before its ex-date.

    A security is looked for under every ticker it had, inside that ticker's
    interval. An event no interval covers takes the last earlier bar under its
    ticker, when no interval covers that bar either.
    """
    closes = bars.select("symbol", "trade_date", "close").drop_nulls().sort("symbol", "trade_date")
    found = (
        _lookups(events, history)
        .sort("symbol", "_look")
        .join_asof(
            closes,
            left_on="_look",
            right_on="trade_date",
            by="symbol",
            strategy="backward",
            check_sortedness=False,
        )
        .filter(
            pl.col("trade_date").is_not_null()
            & (pl.col("start_date").is_null() | (pl.col("trade_date") >= pl.col("start_date")))
        )
    )
    found = attach(found, history, "trade_date").filter(
        pl.col("_known") | pl.col("security_id").is_null()
    )
    return (
        found.sort("trade_date")
        .unique("_event", keep="last")
        .select("_event", pl.col("close").alias("prev_close"))
    )


def needed_sessions(
    actions: pl.DataFrame, sessions: pl.DataFrame, history: pl.DataFrame | None = None
) -> pl.DataFrame:
    """The ``symbol``, ``trade_date`` rows of *sessions* that :func:`derive` reads for *actions*.

    *sessions* are the days with a close, each ticker's in date order. Derive
    given only these closes returns what it returns given them all: the last
    close each event can look back to, the spin-off closes, a session of
    every ticker (whether a ticker has bars at all) and the latest session.
    Taken over every split, dividend and spin-off, a superset of the events
    derive keeps, so more is kept than read, never less.
    """
    schema = {"symbol": pl.String, "trade_date": pl.Date}
    if actions.is_empty() or sessions.is_empty():
        return pl.DataFrame(schema=schema)
    if history is None:
        history = pl.DataFrame(schema=_HISTORY)
    sessions = sessions.select("symbol", "trade_date").sort("symbol", "trade_date")
    keys = actions.filter(
        pl.col("action_type").is_in([*SHARE_ACTIONS, "cash_dividend", "spin_off"])
    ).select("symbol", "ex_date")
    events = attach(keys.unique(), history, "ex_date").with_row_index("_event")
    looked = (
        _lookups(events, history)
        .select("symbol", "_look")
        .unique()
        .sort("symbol", "_look")
        .join_asof(
            sessions.with_columns(pl.col("trade_date").alias("_at")),
            left_on="_look",
            right_on="_at",
            by="symbol",
            strategy="backward",
            check_sortedness=False,
        )
        .select("symbol", "trade_date")
        .drop_nulls()
    )
    parts = [
        looked,
        sessions.group_by("symbol").agg(pl.col("trade_date").min()),
        sessions.filter(pl.col("trade_date") == pl.col("trade_date").max()).head(1),
        actions.filter(pl.col("action_type").is_in(SHARE_ACTIONS)).select(
            "symbol", pl.col("ex_date").alias("trade_date")
        ),
    ]
    if "new_symbol" in actions.columns:
        spins = actions.filter(pl.col("action_type") == "spin_off").select(
            "symbol", "ex_date", "new_symbol"
        )
        parts.append(spins.select("symbol", pl.col("ex_date").alias("trade_date")))
        parts.append(
            spins.select(pl.col("new_symbol").alias("symbol"), "ex_date")
            .drop_nulls()
            .join(sessions, on="symbol")
            .filter(
                (pl.col("trade_date") >= pl.col("ex_date"))
                & (
                    pl.col("trade_date")
                    <= pl.col("ex_date") + pl.duration(days=SPIN_OFF_PRICE_DAYS)
                )
            )
            .select("symbol", "trade_date")
        )
    return pl.concat([part.select(schema.keys()).cast(schema) for part in parts]).unique()


def _spin_off_values(actions: pl.DataFrame, bars: pl.DataFrame) -> pl.DataFrame:
    """``symbol``, ``ex_date``, ``spin_m`` (the multiplier) and ``unpriced`` of each spin-off day."""
    schema = {"symbol": pl.String, "ex_date": pl.Date, "spin_m": pl.Float64, "unpriced": pl.Boolean}
    if "new_symbol" not in actions.columns:
        return pl.DataFrame(schema=schema)
    spins = actions.filter(pl.col("action_type") == "spin_off")
    if spins.is_empty():
        return pl.DataFrame(schema=schema)
    closes = bars.select("symbol", "trade_date", "close").drop_nulls()
    new = closes.select(
        pl.col("symbol").alias("new_symbol"), "trade_date", pl.col("close").alias("new_close")
    ).sort("new_symbol", "trade_date")
    priced = (
        spins.select("symbol", "ex_date", "new_symbol", "new_shares")
        .join(
            closes.rename({"trade_date": "ex_date", "close": "ex_close"}),
            on=["symbol", "ex_date"],
            how="left",
        )
        .sort("new_symbol", "ex_date")
        .join_asof(
            new,
            left_on="ex_date",
            right_on="trade_date",
            by="new_symbol",
            strategy="forward",
            tolerance=f"{SPIN_OFF_PRICE_DAYS}d",
            check_sortedness=False,
        )
    )
    value = (pl.col("new_shares") * pl.col("new_close")).sum()
    unpriced = pl.col("new_close").is_null().any() | pl.col("ex_close").is_null().any()
    return priced.group_by("symbol", "ex_date").agg(
        pl.when(unpriced | (pl.col("ex_close").first() <= 0))
        .then(1.0)
        .otherwise(pl.col("ex_close").first() / (pl.col("ex_close").first() + value))
        .alias("spin_m"),
        unpriced.alias("unpriced"),
    )


def _share_steps(actions: pl.DataFrame) -> pl.DataFrame:
    """``symbol``, ``ex_date``, ``split_m`` (counted rows) and ``alpaca_m`` (Alpaca-only rows)."""
    schema = {
        "symbol": pl.String,
        "ex_date": pl.Date,
        "split_m": pl.Float64,
        "alpaca_m": pl.Float64,
    }
    if "split_from" not in actions.columns:
        return pl.DataFrame(schema=schema)
    shares = actions.filter(pl.col("action_type").is_in(SHARE_ACTIONS))
    if "source" not in shares.columns:
        shares = shares.with_columns(pl.lit(None, dtype=pl.String).alias("source"))
    if "cross_check" not in shares.columns:
        shares = shares.with_columns(pl.lit(None, dtype=pl.String).alias("cross_check"))
    m = pl.col("split_from") / pl.col("split_to")
    from_alpaca = pl.col("source") == CHECKER
    alone = from_alpaca & (pl.col("cross_check") == "alpaca_only")
    return (
        shares.filter(~from_alpaca.fill_null(False) | alone)
        .group_by("symbol", "ex_date")
        .agg(
            pl.when((~from_alpaca.fill_null(False)).any())
            .then(m.filter(~from_alpaca.fill_null(False)).product())
            .alias("split_m"),
            pl.when(alone.any()).then(m.filter(alone).product()).alias("alpaca_m"),
        )
        .select(list(schema))
        .cast(schema)  # type: ignore[arg-type]
    )


def _shows(move: pl.Expr, m: pl.Expr) -> pl.Expr:
    """Whether a close-to-close *move* is nearer the price multiplier *m* than 1, in logs."""
    return (move / m).log().abs() < move.log().abs()


def _visible(m: pl.Expr) -> pl.Expr:
    return pl.max_horizontal(m, 1 / m) >= SPLIT_VISIBLE


def derive(
    actions: pl.DataFrame, bars: pl.DataFrame, history: pl.DataFrame | None = None
) -> pl.DataFrame:
    """The change points in *actions*, using *bars* (``symbol``, ``trade_date``, ``close``) for prices.

    *history* is ``security_attributes``; without it every ticker is its own security.
    An event after the last session in *bars* has not happened yet and is left
    out, so a declared dividend does not move today's price; so is one of a
    ticker whose security has no bars at all.
    """
    empty = pl.DataFrame(schema=SCHEMA)
    if actions.is_empty() or bars.is_empty():
        return empty
    actions = actions.filter(pl.col("ex_date") <= bars["trade_date"].max())
    # A factor restates stored prices; a ticker of no security with bars has none
    # to restate (mutual funds, OTC lines and preferreds pay most of the dividends).
    held = set(bars["symbol"].unique().to_list())
    if history is not None and not history.is_empty():
        ids = history.filter(pl.col("symbol").is_in(list(held)))["security_id"].unique().to_list()
        held |= set(history.filter(pl.col("security_id").is_in(ids))["symbol"].to_list())
    actions = actions.filter(pl.col("symbol").is_in(sorted(held)))
    if actions.is_empty():
        return empty
    if history is None:
        history = pl.DataFrame(schema=_HISTORY)
    no_dividends = pl.DataFrame(
        schema={"symbol": pl.String, "ex_date": pl.Date, "cash": pl.Float64}
    )
    splits = _share_steps(actions)
    dividends = (
        actions.filter(
            (pl.col("action_type") == "cash_dividend")
            & (pl.col("currency") == "USD")
            & (pl.col("cash") > 0)
        )
        .group_by("symbol", "ex_date")
        .agg(pl.col("cash").sum())
        if "cash" in actions.columns
        else no_dividends
    )
    spins = _spin_off_values(actions, bars)
    if splits.is_empty() and dividends.is_empty() and spins.is_empty():
        return empty
    keys = pl.concat(
        [frame.select("symbol", "ex_date") for frame in (splits, dividends, spins) if frame.height]
    )
    on_day = bars.select(
        "symbol", pl.col("trade_date").alias("ex_date"), pl.col("close").alias("ex_close")
    )
    events = attach(
        keys.unique()
        .join(splits, on=["symbol", "ex_date"], how="left")
        .join(dividends, on=["symbol", "ex_date"], how="left")
        .join(spins, on=["symbol", "ex_date"], how="left")
        .join(on_day.drop_nulls(), on=["symbol", "ex_date"], how="left")
        .with_columns(
            pl.col("spin_m").fill_null(1.0),
            pl.col("unpriced").fill_null(False),
        ),
        history,
        "ex_date",
    ).with_row_index("_event")
    events = events.join(_prior_closes(events, bars, history), on="_event", how="left")
    move = pl.col("ex_close") / pl.col("prev_close")
    priced = pl.col("ex_close").is_not_null() & pl.col("prev_close").is_not_null()
    alpaca_counts = pl.col("alpaca_m").is_not_null() & (
        ~_visible(pl.col("alpaca_m")) | (priced & _shows(move, pl.col("alpaca_m")))
    )
    events = events.with_columns(
        (
            pl.col("split_m").is_not_null()
            & _visible(pl.col("split_m"))
            & priced
            & ~_shows(move, pl.col("split_m") * pl.col("spin_m"))
        )
        .fill_null(False)
        .alias("_unseen"),
    ).with_columns(
        (
            pl.when(pl.col("_unseen")).then(1.0).otherwise(pl.col("split_m").fill_null(1.0))
            * pl.when(alpaca_counts).then(pl.col("alpaca_m")).otherwise(1.0)
        ).alias("share_m"),
    )
    basis = pl.col("prev_close") * pl.col("share_m")
    paid = pl.col("cash")
    missing = paid.is_not_null() & (pl.col("prev_close").is_null() | (basis <= 0))
    exceeds = paid.is_not_null() & ~missing & (paid >= basis)
    dividend_m = (
        pl.when(paid.is_null() | missing | exceeds).then(1.0).otherwise((basis - paid) / basis)
    )
    flags = pl.concat_list(
        pl.when(missing)
        .then(pl.lit([MISSING_PRIOR_CLOSE]))
        .when(exceeds)
        .then(pl.lit([DIVIDEND_EXCEEDS_PRICE]))
        .otherwise(_NO_FLAG),
        pl.when(pl.col("unpriced")).then(pl.lit([MISSING_SPIN_OFF_PRICE])).otherwise(_NO_FLAG),
        pl.when(pl.col("_unseen")).then(pl.lit([SPLIT_NOT_IN_PRICES])).otherwise(_NO_FLAG),
    )
    found = events.with_columns(
        price_factor=pl.col("share_m") * pl.col("spin_m"),
        share_factor=pl.col("share_m"),
        dividend_factor=dividend_m,
        flags=flags,
    )
    # An Alpaca-only split the prices do not show, alone on its day, changes nothing.
    unchanged = (
        (pl.col("price_factor") == 1.0)
        & (pl.col("dividend_factor") == 1.0)
        & (pl.col("flags").list.len() == 0)
        & pl.col("cash").is_null()
        & pl.col("split_m").is_null()
    )
    return (
        found.filter(~unchanged)
        .select(list(SCHEMA))
        .cast(SCHEMA)  # type: ignore[arg-type]
        .sort("ex_date", "symbol")
    )
