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
stands in when it starts late, and only a session it traded in counts: the
ticker can still carry the frozen last close of a company that used it before
(BTC's 99.11 when Grayscale's fund took the ticker). Alpaca counts the shares
received per share before a consolidation of the same day, so they are put in
terms of the shares after it (Honeywell's 2026 1-for-2). A spin-off moves ``price_factor`` and not
``share_factor``, because the number of shares does not change. One without
both prices is left out and flagged.

Massive's (or a watchlist source's) splits count. An Alpaca split, reverse split or stock
dividend counts only where Massive has none (``cross_check`` is
``alpaca_only``), and then only when the ex-date close against the previous
close shows it, or when the ratio is under ``SPLIT_VISIBLE`` and too small to
see in prices. For agreeing reverse splits dated differently, the earlier
report can also establish the effective session when prices show the move.
The closes show a split when their move, less a spin-off's of the same day, is
nearer its ratio than no change, on a log scale: a penny stock can move 40% past the ratio on
the day, so a tolerance around the ratio flags real splits. Any other split
of a visible ratio the closes do not show is left out and flagged too: the
bars are not in pre-split shares, so it would only put its ratio into that
day's return. Measured 2016-2026 (2026-12-09): of the reverse splits only
Alpaca reports, 80 show in the prices and 62 do not. Of the 33 other splits
the closes do not show, 26 Massive alone reports, among them TotalEnergies'
scrip dividends as 1:74 to 1:92 splits and 1:1000 to 1:5000 ones of flat
penny stocks (returns of 74x to 5009x), and 7 both report, whose bars are
already restated (Badger Meter's 2016 2:1).

A split counts on the session whose close shows it: the security's first bar
on or after its ex-date (the ex-date's own when it has one) when that close
shows it, else the first later bar within ``SHIFT_DAYS`` that does, flagged
``split_redated``: Alpaca dates some reverse splits a session or more early,
and a halted stock's vendor repeats the old close with no volume until it
trades again (AIM's 1:100 in 2025: five untraded sessions). A split reported
under a ticker that ended up to ``RENAMED_DAYS`` before its ex-date is the
security's that held it: Alpaca reports a reverse split under the old ticker
on the new one's first day (TOCA to FBRX, MGTA to DNTH), also when the old
ticker passes to another security that day (FIXX to QTTB). Its row is under
the ticker of the session it counts on, so returns find it. Measured on a
copy of the lake (2026-12-19): 71 splits counted that were left out before,
nearly all of them under the old ticker, and 22 redated.

A stock merger of a ticker into itself, for shares alone, is an exchange of every
share for ``new_shares`` new ones and counts as a split of that ratio, on the
session whose close shows it and only then (:func:`_exchanges`).

Reverse splits no source records are inferred in :mod:`.infer`.

Other mergers, rights and worthless removals change no earlier price and are left
out; delisting returns use them.

The previous close is the security's, not the ticker's: on the first day
under a new ticker it is the last close under the old one, and a close of
another security that used the ticker earlier is never taken.
"""

from __future__ import annotations

from datetime import date

import polars as pl

from usequity.datasets.adj_factors import infer as inferred
from usequity.datasets.adj_factors.spec import (
    DIVIDEND_EXCEEDS_PRICE,
    MISSING_PRIOR_CLOSE,
    MISSING_SPIN_OFF_PRICE,
    SPLIT_NOT_IN_PRICES,
    SPLIT_REDATED,
)
from usequity.datasets.corporate_actions import notices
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
#: How many days after its ex-date a split may first show in the closes.
SHIFT_DAYS = 10


#: The smallest ratio, either way, at which an exchange of shares is judged by the closes.
EXCHANGE_VISIBLE = 1.1
#: How near a split of the same ticker reports the same exchange.
EXCHANGE_DAYS = 5


def _window_end() -> pl.Expr:
    # SEC 0001362705-23-000097. Trading resumed July 31 after a suspension.
    snmp = (pl.col("symbol") == "SNMP") & (pl.col("ex_date") == date(2023, 7, 18))
    return (
        pl.when(snmp)
        .then(pl.lit(date(2023, 7, 31)))
        .otherwise(pl.col("ex_date") + pl.duration(days=SHIFT_DAYS))
    )


#: How many days before an ex-date the ticker a split is reported under may have ended.
RENAMED_DAYS = 5
_NO_FLAG: pl.Expr = pl.lit([], dtype=pl.List(pl.String))
#: Whose bars an event reads: its security's, else its own ticker's.
_OWNER: pl.Expr = pl.coalesce(pl.col("security_id"), pl.lit("ticker:") + pl.col("symbol"))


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


def _resolve(events: pl.DataFrame, history: pl.DataFrame) -> pl.DataFrame:
    """*events* (``symbol``, ``ex_date``, ...) with ``security_id`` and ``_entity``.

    An event belongs to the security whose interval of its ticker ended up to
    :data:`RENAMED_DAYS` before its ex-date, if one did, even when another
    security holds the ticker from then on: a new holder does not split in
    its first days, an old one renaming does.
    """
    found = attach(events, history, "ex_date")
    ended = history.filter(pl.col("end_date").is_not_null()).select(
        "symbol", pl.col("end_date").alias("_ended"), pl.col("security_id").alias("_renamed")
    )
    loose = (
        found.select("symbol", "ex_date")
        .unique()
        .join(ended, on="symbol")
        .filter(
            (pl.col("_ended") < pl.col("ex_date"))
            & (pl.col("_ended") >= pl.col("ex_date") - pl.duration(days=RENAMED_DAYS))
        )
        .sort("_ended")
        .unique(["symbol", "ex_date"], keep="last")
        .select("symbol", "ex_date", "_renamed")
    )
    return (
        found.join(loose, on=["symbol", "ex_date"], how="left")
        .with_columns(pl.coalesce("_renamed", "security_id").alias("security_id"))
        .drop("_renamed")
        .with_columns(_OWNER.alias("_entity"))
    )


def _exchanges(actions: pl.DataFrame) -> pl.DataFrame:
    """``symbol``, ``ex_date`` and ``m`` of each merger of a ticker into itself, for shares alone.

    A holding company or a converted bank takes over the ticker and gives
    ``new_shares`` of its own for each old share, which restates prices as a
    split does (Uniti's 0.6029 in 2025). One the vendors also report as a
    split is left to that row, and one within ``EXCHANGE_VISIBLE`` of one for
    one cannot be told from a day's move.
    """
    schema = {"symbol": pl.String, "ex_date": pl.Date, "m": pl.Float64}
    if not {"new_symbol", "new_shares", "cash"} <= set(actions.columns):
        return pl.DataFrame(schema=schema)
    m = 1 / pl.col("new_shares")
    found = actions.filter(
        pl.col("action_type") == "stock_merger",
        pl.col("new_symbol") == pl.col("symbol"),
        pl.col("new_shares") > 0,
        pl.col("cash").fill_null(0.0) == 0.0,
        pl.max_horizontal(m, 1 / m) >= EXCHANGE_VISIBLE,
    ).select("symbol", "ex_date", m.alias("m"))
    splits = actions.filter(pl.col("action_type").is_in(SHARE_ACTIONS)).select(
        "symbol", pl.col("ex_date").alias("_split")
    )
    told = (
        found.join(splits, on="symbol")
        .filter((pl.col("ex_date") - pl.col("_split")).abs() <= pl.duration(days=EXCHANGE_DAYS))
        .select("symbol", "ex_date")
    )
    return (
        found.join(told, on=["symbol", "ex_date"], how="anti")
        .unique(["symbol", "ex_date"], keep="first", maintain_order=True)
        .cast(schema)  # type: ignore[arg-type]
    )


def _share_events(actions: pl.DataFrame, history: pl.DataFrame) -> pl.DataFrame:
    """The resolved ``symbol``, ``ex_date``, ``security_id``, ``_entity`` of *actions*' splits
    and exchanges."""
    keys = pl.concat(
        [
            actions.filter(pl.col("action_type").is_in(SHARE_ACTIONS)).select("symbol", "ex_date"),
            _exchanges(actions).select("symbol", "ex_date"),
        ]
    )
    return _resolve(keys.unique(), history)


def _window(events: pl.DataFrame, bars: pl.DataFrame, history: pl.DataFrame) -> pl.DataFrame:
    """Each event's own bars from its ex-date to :data:`SHIFT_DAYS` after, oldest first.

    ``_part``, ``trade_date``, ``symbol`` and ``close``: the bars of the
    event's ``_entity`` (its security's, or its ticker's bars no interval
    covers), one per day.
    """
    owned = attach(
        bars.select("symbol", "trade_date", "close").drop_nulls(), history, "trade_date"
    ).select("symbol", "trade_date", "close", _OWNER.alias("_entity"))
    return (
        events.select("_part", "_entity", "ex_date")
        .join(owned, on="_entity")
        .filter(
            (pl.col("trade_date") >= pl.col("ex_date")) & (pl.col("trade_date") <= _window_end())
        )
        .sort("_part", "trade_date", "symbol")
        .unique(["_part", "trade_date"], keep="first", maintain_order=True)
        .select("_part", "trade_date", "symbol", "close")
    )


def needed_sessions(
    actions: pl.DataFrame, sessions: pl.DataFrame, history: pl.DataFrame | None = None
) -> pl.DataFrame:
    """The ``symbol``, ``trade_date`` rows of *sessions* that :func:`derive` reads for *actions*.

    *sessions* are the days with a close, each ticker's in date order. Derive
    given only these closes returns what it returns given them all: the last
    close each event can look back to, every session a split may show in, the
    spin-off closes, a session of every ticker (whether a ticker has bars at
    all) and the latest session. Taken over every split, dividend and
    spin-off, a superset of the events derive keeps, so more is kept than
    read, never less. Inferred splits read the whole history, through
    :func:`.infer.jumps`, and need none of these.
    """
    schema = {"symbol": pl.String, "trade_date": pl.Date}
    if actions.is_empty() or sessions.is_empty():
        return pl.DataFrame(schema=schema)
    if history is None:
        history = pl.DataFrame(schema=_HISTORY)
    sessions = sessions.select("symbol", "trade_date").sort("symbol", "trade_date")
    keys = actions.filter(pl.col("action_type").is_in(["cash_dividend", "spin_off"])).select(
        "symbol", "ex_date"
    )
    shares = _share_events(actions, history)
    events = pl.concat(
        [
            attach(keys.unique(), history, "ex_date"),
            shares.select("symbol", "ex_date", "security_id"),
        ]
    ).with_row_index("_event")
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
    # Every ticker the security had, or the event's own, from the ex-date on.
    tickers = pl.concat(
        [
            shares.filter(pl.col("security_id").is_not_null())
            .select("ex_date", "security_id")
            .join(history.select("security_id", "symbol"), on="security_id")
            .select("symbol", "ex_date"),
            shares.select("symbol", "ex_date"),
        ]
    ).unique()
    windows = (
        tickers.join(sessions, on="symbol")
        .filter(
            (pl.col("trade_date") >= pl.col("ex_date")) & (pl.col("trade_date") <= _window_end())
        )
        .select("symbol", "trade_date")
    )
    parts = [
        looked,
        windows,
        sessions.group_by("symbol").agg(pl.col("trade_date").min()),
        sessions.filter(pl.col("trade_date") == pl.col("trade_date").max()).head(1),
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


def _spin_off_values(
    actions: pl.DataFrame, bars: pl.DataFrame, steps: pl.DataFrame
) -> pl.DataFrame:
    """``symbol``, ``ex_date``, ``spin_m`` (the multiplier) and ``unpriced`` of each spin-off day.

    *steps* is :func:`_share_steps`, for the consolidations of the same day.
    """
    schema = {"symbol": pl.String, "ex_date": pl.Date, "spin_m": pl.Float64, "unpriced": pl.Boolean}
    if "new_symbol" not in actions.columns:
        return pl.DataFrame(schema=schema)
    spins = actions.filter(pl.col("action_type") == "spin_off")
    if spins.is_empty():
        return pl.DataFrame(schema=schema)
    closes = bars.select("symbol", "trade_date", "close").drop_nulls()
    traded = bars.filter(pl.col("volume") > 0) if "volume" in bars.columns else bars
    if "source" in spins.columns and steps.height:
        merged = (
            steps.with_columns(m=pl.coalesce("split_m", "alpaca_m"))
            .filter(pl.col("m") > 1)
            .group_by("symbol", "ex_date")
            .agg(pl.col("m").first())
        )
        old_shares = (pl.col("source") == CHECKER).fill_null(False) & pl.col("m").is_not_null()
        spins = spins.join(merged, on=["symbol", "ex_date"], how="left").with_columns(
            new_shares=pl.col("new_shares") * pl.when(old_shares).then("m").otherwise(1.0)
        )
    new = (
        traded.select("symbol", "trade_date", "close")
        .drop_nulls()
        .select(
            pl.col("symbol").alias("new_symbol"), "trade_date", pl.col("close").alias("new_close")
        )
        .sort("new_symbol", "trade_date")
    )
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
    shares = notices.net_reverse_splits(shares)
    m = pl.col("split_from") / pl.col("split_to")
    from_alpaca = (pl.col("source") == CHECKER).fill_null(False)
    reverse = pl.col("action_type") == "reverse_split"
    agreed = reverse & (pl.col("cross_check") == "both").fill_null(False)
    # A confirmed consolidation can coexist with a spurious forward split
    # (HUGE to QNTM). Do not net an unconfirmed opposite report against it.
    day = ["symbol", "ex_date"]
    opposite = (pl.col("action_type") == "split") & (pl.col("cross_check") == "unconfirmed")
    shares = shares.filter(~(opposite.fill_null(False) & agreed.any().over(day)))
    alternate = agreed & ~(reverse & ~from_alpaca).any().over(day) & _visible(m)
    alone = from_alpaca & ((pl.col("cross_check") == "alpaca_only") | alternate)
    # Equivalent reverse ratios may be quoted using different units (17:4
    # and 4.25:1). Preserve distinct forward distributions on the same day.
    primary = m.filter(~from_alpaca)
    return (
        shares.with_columns(alone.alias("_check"))
        .filter(~from_alpaca | pl.col("_check"))
        .group_by(*day, reverse.alias("_reverse"))
        .agg(
            pl.when((~from_alpaca).any())
            .then(
                pl.when(reverse.all()).then(primary.unique().product()).otherwise(primary.product())
            )
            .alias("split_m"),
            pl.when(pl.col("_check").any())
            .then(m.filter(pl.col("_check")).product())
            .alias("alpaca_m"),
        )
        .select(list(schema))
        .cast(schema)  # type: ignore[arg-type]
    )


def _shows(move: pl.Expr, m: pl.Expr, spun: pl.Expr | None = None) -> pl.Expr:
    """Whether a close-to-close *move* is nearer the price multiplier *m* than 1, in logs.

    Only a move the same way as *m* and more than half of it, in logs, is.
    *spun* is what a spin-off of that day takes from the price; it is set aside first.
    """
    rest = move if spun is None else move / spun
    return (rest / m).log().abs() < rest.log().abs()


def _visible(m: pl.Expr) -> pl.Expr:
    return pl.max_horizontal(m, 1 / m) >= SPLIT_VISIBLE


_SHARE_ROWS = {
    "symbol": pl.String,
    "ex_date": pl.Date,
    "share_m": pl.Float64,
    "flags": pl.List(pl.String),
}


def _place(
    splits: pl.DataFrame,
    exchanges: pl.DataFrame,
    spins: pl.DataFrame,
    bars: pl.DataFrame,
    history: pl.DataFrame,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Where each split counts: share rows, and the multiplier of the ones on their own ex-date.

    *splits* is :func:`_share_steps`, *exchanges* :func:`_exchanges`. The rows are ``symbol``, ``ex_date``
    (the session it counts on), ``share_m`` (1 for a flagged split left
    out) and ``flags``; the second frame is ``symbol``, ``ex_date`` and
    ``basis_m`` by the event's own key, for the same day's dividend.
    """
    parts = pl.concat(
        [
            splits.filter(pl.col("split_m").is_not_null()).select(
                "symbol", "ex_date", pl.col("split_m").alias("m"), pl.lit(False).alias("_alone")
            ),
            splits.filter(pl.col("alpaca_m").is_not_null()).select(
                "symbol", "ex_date", pl.col("alpaca_m").alias("m"), pl.lit(True).alias("_alone")
            ),
            exchanges.with_columns(pl.lit(True).alias("_alone")),
        ]
    ).join(
        exchanges.select("symbol", "ex_date", pl.lit(True).alias("_swap")),
        on=["symbol", "ex_date"],
        how="left",
    )
    parts = (
        _resolve(parts, history)
        .with_row_index("_part")
        .join(spins.select("symbol", "ex_date", "spin_m"), on=["symbol", "ex_date"], how="left")
        .with_columns(pl.col("spin_m").fill_null(1.0))
    )
    prior = _prior_closes(parts.rename({"_part": "_event"}), bars, history).rename(
        {"_event": "_part"}
    )
    window = (
        _window(parts, bars, history)
        .join(prior, on="_part", how="left")
        .with_columns(
            pl.col("close").shift(1).over("_part").fill_null(pl.col("prev_close")).alias("_prev")
        )
        .join(parts.select("_part", "ex_date", "m", "spin_m"), on="_part")
    )
    move = pl.col("close") / pl.col("_prev")
    # The first bar on or after the ex-date judges the split; the ex-date's when it has one.
    spun = pl.when(pl.col("trade_date") == pl.col("ex_date")).then(pl.col("spin_m")).otherwise(1.0)
    first = (
        window.group_by("_part", maintain_order=True)
        .first()
        .select(
            "_part",
            pl.col("trade_date").alias("_f_date"),
            pl.col("symbol").alias("_f_symbol"),
            pl.col("_prev").is_not_null().alias("_priced"),
            _shows(move, pl.col("m"), spun).fill_null(False).alias("_f_shows"),
        )
    )
    later = (
        window.join(first.select("_part", "_f_date"), on="_part")
        .filter((pl.col("trade_date") > pl.col("_f_date")) & _shows(move, pl.col("m")))
        .group_by("_part", maintain_order=True)
        .first()
        .select("_part", pl.col("trade_date").alias("_l_date"), pl.col("symbol").alias("_l_symbol"))
    )
    found = (
        parts.join(first, on="_part", how="left")
        .join(later, on="_part", how="left")
        .with_columns(pl.col("_f_shows").fill_null(False), pl.col("_priced").fill_null(False))
    )
    # An exchange's date is the merger's, often the session before the new shares trade.
    faint = ~_visible(pl.col("m")) & pl.col("_swap").is_null()
    seen = faint | pl.col("_f_shows")
    redated = ~seen & pl.col("_l_date").is_not_null()
    # A source's split the closes cannot judge counts; one they contradict is flagged.
    trusted = ~seen & ~redated & ~pl.col("_alone")
    contradicted = trusted & pl.col("_priced")
    placed = found.with_columns(
        pl.when(redated)
        .then(pl.col("_l_date"))
        .otherwise(pl.coalesce("_f_date", "ex_date"))
        .alias("_at"),
        pl.when(redated)
        .then(pl.col("_l_symbol"))
        .otherwise(pl.coalesce("_f_symbol", "symbol"))
        .alias("_as"),
        pl.when(seen | redated | (trusted & ~contradicted))
        .then(pl.col("m"))
        .otherwise(1.0)
        .alias("share_m"),
        pl.when(redated)
        .then(pl.lit([SPLIT_REDATED]))
        .when(contradicted)
        .then(pl.lit([SPLIT_NOT_IN_PRICES]))
        .otherwise(_NO_FLAG)
        .alias("flags"),
    ).filter(seen | redated | trusted)
    # The same consolidation can land here under the old and new symbols,
    # or twice when an earlier report shifts to the actual trading session.
    # Resolve first, then count it once, including in the cash dividend basis.
    reverse = placed.filter(pl.col("share_m") > 1)
    if reverse.height:
        reverse = (
            reverse.with_columns(
                (pl.col("ex_date") != pl.col("_at")).alias("_shifted"),
                (pl.col("symbol") != pl.col("_as")).alias("_renamed"),
            )
            .sort("_alone", "_shifted", "_renamed", "ex_date", "symbol")
            .unique(["_entity", "_at", "share_m"], keep="first")
            .select(placed.columns)
        )
        # A recently retired ticker can already trade for another owner.
        # Without a bar for the intended owner, never publish on the new one.
        unpriced = reverse.filter(pl.col("_f_date").is_null())
        if unpriced.height:
            wrong_owner = attach(
                unpriced.select("_part", "symbol", "ex_date", "_entity"), history, "ex_date"
            ).filter(_OWNER != pl.col("_entity"))
            reverse = reverse.join(wrong_owner.select("_part"), on="_part", how="anti")
        placed = pl.concat([placed.filter(pl.col("share_m") <= 1), reverse])
    rows = (
        placed.group_by(pl.col("_as").alias("symbol"), pl.col("_at").alias("ex_date"))
        .agg(
            pl.col("share_m").product(),
            pl.col("flags").list.explode(keep_nulls=False, empty_as_null=False).unique().sort(),
        )
        .select(list(_SHARE_ROWS))
        .cast(_SHARE_ROWS)  # type: ignore[arg-type]
    )
    basis = (
        placed.filter(~redated)
        .group_by("symbol", "ex_date")
        .agg(pl.col("share_m").product().alias("basis_m"))
    )
    return rows, basis


def derive(
    actions: pl.DataFrame,
    bars: pl.DataFrame,
    history: pl.DataFrame | None = None,
    *,
    jumps: pl.DataFrame | None = None,
    filings: pl.DataFrame | None = None,
    types: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """The change points in *actions*, using *bars* (``symbol``, ``trade_date``, ``close``,
    and ``volume`` where known) for prices.

    *history* is ``security_attributes``; without it every ticker is its own security.
    An event after the last session in *bars* has not happened yet and is left
    out, so a declared dividend does not move today's price; so is one of a
    ticker whose security has no bars at all. *jumps* (:func:`.infer.jumps`
    over the whole history), *filings* (8-Ks: ``cik``, ``filed``, ``items``)
    and *types* (``security_id``, ``asset_type``, ``cik``) add the splits
    :mod:`.infer` finds; without them none are inferred.
    """
    empty = pl.DataFrame(schema=SCHEMA)
    if bars.is_empty():
        return empty
    if history is None:
        history = pl.DataFrame(schema=_HISTORY)
    found = _recorded(actions, bars, history) if actions.height else empty
    if jumps is None or filings is None or types is None:
        return found
    counted = found.filter(pl.col("share_factor") != 1.0).select("symbol", "ex_date")
    guessed = inferred.infer(jumps, counted, filings, types).select(
        "ex_date",
        "symbol",
        pl.col("share_factor").alias("price_factor"),
        "share_factor",
        pl.lit(1.0).alias("dividend_factor"),
        "flags",
    )
    if guessed.is_empty():
        return found
    return (
        pl.concat([found, guessed.cast(SCHEMA)])  # type: ignore[arg-type]
        .group_by("ex_date", "symbol")
        .agg(
            pl.col("price_factor").product(),
            pl.col("share_factor").product(),
            pl.col("dividend_factor").product(),
            pl.col("flags").list.explode(keep_nulls=False, empty_as_null=False).unique().sort(),
        )
        .select(list(SCHEMA))
        .sort("ex_date", "symbol")
    )


def _recorded(actions: pl.DataFrame, bars: pl.DataFrame, history: pl.DataFrame) -> pl.DataFrame:
    """The factors of the splits, dividends and spin-offs in *actions*."""
    empty = pl.DataFrame(schema=SCHEMA)
    actions = actions.filter(pl.col("ex_date") <= bars["trade_date"].max())
    # A factor restates stored prices; a ticker of no security with bars has none
    # to restate (mutual funds, OTC lines and preferreds pay most of the dividends).
    held = set(bars["symbol"].unique().to_list())
    if not history.is_empty():
        ids = history.filter(pl.col("symbol").is_in(list(held)))["security_id"].unique().to_list()
        held |= set(history.filter(pl.col("security_id").is_in(ids))["symbol"].to_list())
    actions = actions.filter(pl.col("symbol").is_in(sorted(held)))
    if actions.is_empty():
        return empty
    no_dividends = pl.DataFrame(
        schema={"symbol": pl.String, "ex_date": pl.Date, "cash": pl.Float64}
    )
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
    # The simultaneous cash return masks the reverse split in the raw close.
    # Resolve both legs to the new ticker before calculating the cash basis.
    confirmed = notices.confirmed(actions, history)
    share_actions = actions.filter(~notices.leg()) if confirmed else actions
    steps = _share_steps(share_actions)
    spins = _spin_off_values(actions, bars, steps)
    shares, basis = _place(steps, _exchanges(share_actions), spins, bars, history)
    if confirmed:
        event = {"symbol": notices.NEW, "ex_date": notices.EX_DATE}
        shares = shares.vstack(
            pl.DataFrame([{**event, "share_m": notices.RATIO, "flags": []}], schema=shares.schema)
        )
        basis = basis.vstack(
            pl.DataFrame([{**event, "basis_m": notices.RATIO}], schema=basis.schema)
        )
    if shares.is_empty() and dividends.is_empty() and spins.is_empty():
        return empty
    keys = pl.concat(
        [frame.select("symbol", "ex_date") for frame in (shares, dividends, spins) if frame.height]
    )
    events = attach(
        keys.unique()
        .join(shares, on=["symbol", "ex_date"], how="left")
        .join(basis, on=["symbol", "ex_date"], how="left")
        .join(dividends, on=["symbol", "ex_date"], how="left")
        .join(spins, on=["symbol", "ex_date"], how="left")
        .with_columns(
            pl.col("share_m").fill_null(1.0),
            pl.col("basis_m").fill_null(1.0),
            pl.col("flags").fill_null(_NO_FLAG),
            pl.col("spin_m").fill_null(1.0),
            pl.col("unpriced").fill_null(False),
        ),
        history,
        "ex_date",
    ).with_row_index("_event")
    events = events.join(_prior_closes(events, bars, history), on="_event", how="left")
    basis_close = pl.col("prev_close") * pl.col("basis_m")
    paid = pl.col("cash")
    missing = paid.is_not_null() & (pl.col("prev_close").is_null() | (basis_close <= 0))
    exceeds = paid.is_not_null() & ~missing & (paid >= basis_close)
    dividend_m = (
        pl.when(paid.is_null() | missing | exceeds)
        .then(1.0)
        .otherwise((basis_close - paid) / basis_close)
    )
    flags = pl.concat_list(
        pl.when(missing)
        .then(pl.lit([MISSING_PRIOR_CLOSE]))
        .when(exceeds)
        .then(pl.lit([DIVIDEND_EXCEEDS_PRICE]))
        .otherwise(_NO_FLAG),
        pl.when(pl.col("unpriced")).then(pl.lit([MISSING_SPIN_OFF_PRICE])).otherwise(_NO_FLAG),
        pl.col("flags"),
    )
    found = events.with_columns(
        price_factor=pl.col("share_m") * pl.col("spin_m"),
        share_factor=pl.col("share_m"),
        dividend_factor=dividend_m,
        flags=flags,
    )
    unchanged = (
        (pl.col("price_factor") == 1.0)
        & (pl.col("dividend_factor") == 1.0)
        & (pl.col("flags").list.len() == 0)
        & pl.col("cash").is_null()
    )
    return (
        found.filter(~unchanged)
        .select(list(SCHEMA))
        .cast(SCHEMA)  # type: ignore[arg-type]
        .sort("ex_date", "symbol")
    )
