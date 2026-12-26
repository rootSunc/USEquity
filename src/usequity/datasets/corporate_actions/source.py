"""Splits and cash dividends from Massive, the rest from Alpaca, under the ticker of the ex-date.

Massive reports an event under the ticker it associates with the security now
(Anthem's 2005 split comes back as ELV, a ticker that did not exist then).
The bars are stored under the ticker of the day, so each event is rewritten
to the ticker its security used on the ex-date. A ticker the history does not
know is kept as the vendor spelled it. A dividend of a reused ticker may be its
former holder's; the bars and Alpaca settle whose (``filing``). Alpaca reports spin-offs under the
tickers of the ex-date already.

Massive has no spin-offs; it restates one as a split whose ratio is the drop
in value (GE's GE HealthCare spin-off is a 1000:1281 split). Such a split is
not a change in the number of shares, so it is dropped wherever Alpaca has a
spin-off of the same ticker within ``SPIN_OFF_WINDOW``.

Alpaca's splits, reverse splits and stock dividends are stored beside
Massive's, and :func:`reconcile` pairs the two: each such row since
``ALPACA_FLOOR`` says whether the other source reports it (``cross_check``),
and a Massive split Alpaca calls a stock dividend is one. Massive's row is
the one the factors use; an Alpaca row only when Massive has none
(:mod:`usequity.datasets.adj_factors.derive`). Measured 2016-2026 (2026-12-09):
3,530 reverse splits both report, 171 only Alpaca and 187 only Massive.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta

import polars as pl
from equitylake_core.source import Fetcher, gather

from usequity.datasets.corporate_actions import filing, notices
from usequity.datasets.corporate_actions.alpaca import Actions, parse_actions
from usequity.datasets.corporate_actions.alpaca import Dividends as Witness
from usequity.datasets.corporate_actions.massive import (
    Dividends,
    Splits,
    parse_dividends,
    parse_splits,
)
from usequity.datasets.corporate_actions.spec import SHARE_ACTIONS
from usequity.intervals import attach
from usequity.sources import alpaca, massive

#: Dividends before the first stored bar cannot change a price we hold.
DIVIDEND_FLOOR = date(2016, 1, 1)
#: How far an incremental fetch overlaps what is already stored.
OVERLAP = timedelta(days=14)
#: Alpaca actions are asked for from this day on; the bars start in 2016.
ALPACA_FLOOR = date(2016, 1, 1)
#: How far a Massive split may be from an Alpaca spin-off and still be its restatement.
SPIN_OFF_WINDOW = timedelta(days=3)
#: How far apart two sources' dates of one split may be.
CHECK_WINDOW = timedelta(days=3)
#: How far apart two sources' ratios of one split may be, relative.
RATIO_TOLERANCE = 0.01
#: Massive's dividend types for an ordinary dividend; any other is special.
REGULAR = ("CD", "recurring")

SCHEMA = {
    "ex_date": pl.Date,
    "symbol": pl.String,
    "action_type": pl.String,
    "seq": pl.Int32,
    "split_from": pl.Float64,
    "split_to": pl.Float64,
    "cash": pl.Float64,
    "currency": pl.String,
    "new_symbol": pl.String,
    "new_shares": pl.Float64,
    "kind": pl.String,
    "source": pl.String,
    "cross_check": pl.String,
}


def tickers_on(history: pl.DataFrame, events: pl.DataFrame) -> pl.DataFrame:
    """*events* with a ``symbol`` column: the ticker its security used on ``ex_date``.

    *events* has ``vendor_symbol`` and ``ex_date``. The security is the one that
    holds ``vendor_symbol`` most recently, and the symbol is whichever ticker
    that security used on the ex-date.
    """
    if events.is_empty() or history.is_empty():
        return events.with_columns(pl.col("vendor_symbol").alias("symbol"))
    latest = (
        history.with_columns(pl.col("end_date").fill_null(date(9999, 12, 31)).alias("_end"))
        .sort("symbol", "_end", "start_date")
        .group_by("symbol", maintain_order=True)
        .tail(1)
        .select(pl.col("symbol").alias("vendor_symbol"), "security_id")
    )
    spans = history.select(
        "security_id", pl.col("symbol").alias("at_time"), "start_date", "end_date"
    )
    covers = (pl.col("start_date").is_null() | (pl.col("start_date") <= pl.col("ex_date"))) & (
        pl.col("end_date").is_null() | (pl.col("end_date") >= pl.col("ex_date"))
    )
    indexed = events.with_row_index("_row")
    found = (
        indexed.join(latest, on="vendor_symbol", how="left")
        .join(spans, on="security_id", how="left")
        .filter(covers)
        .unique("_row", keep="first", maintain_order=True)
        .select("_row", "at_time")
    )
    mapped = (
        indexed.join(found, on="_row", how="left")
        .with_columns(pl.coalesce("at_time", "vendor_symbol").alias("symbol"))
        .drop("_row", "at_time")
    )
    return notices.share_owners(mapped, history)


def dividends_on(
    fetcher: Fetcher,
    history: pl.DataFrame,
    events: pl.DataFrame,
    bars: Callable[[list[str]], pl.DataFrame] | None,
    alpaca_actions: bool,
) -> pl.DataFrame:
    """:func:`tickers_on` for dividends, less the moves onto a ticker's later holder.

    *bars* gives the ``symbol`` and ``trade_date`` of some tickers' bars with volume;
    without it every move stands. Alpaca is asked only about dividends whose
    two tickers both traded, usually none in a daily window.
    """
    events = tickers_on(history, events)
    moving = pl.col("symbol") != pl.col("vendor_symbol")
    moved = events.filter(moving)
    if bars is None or moved.is_empty():
        return events
    held = bars(sorted({*moved["vendor_symbol"], *moved["symbol"]}))
    open_ = filing.contested(moved, held)
    witness = pl.DataFrame(schema=filing.WITNESS)
    if alpaca_actions and open_.height:
        names = [*open_["vendor_symbol"], *open_["symbol"]]
        asked = Witness(names, open_["ex_date"].min(), open_["ex_date"].max())  # type: ignore[arg-type]
        found = _gathered(fetcher, asked)
        witness = witness if found.is_empty() else found
    return pl.concat([events.filter(~moving), filing.settle(moved, held, witness)])


def refile(actions: pl.DataFrame, history: pl.DataFrame) -> tuple[pl.DataFrame, int, int]:
    """*actions* with each row no interval covers moved to the ticker its symbol's
    security used on the ex-date (:func:`tickers_on`), as a fetch files it.

    Rows filed under a security's later ticker stay unidentified once
    intervals start when the ticker did. Drop copies only when the source
    and terms agree. Sequence numbers are local to the old ticker. Returns the
    actions, how many rows moved and how many copies were dropped.
    """
    key = ["ex_date", "symbol", "action_type", "seq"]
    owned = attach(actions, history, "ex_date")
    loose = owned.filter(pl.col("security_id").is_null()).drop("security_id")
    if loose.is_empty():
        return actions, 0, 0
    mapped = tickers_on(history, loose.rename({"symbol": "vendor_symbol"}))
    moved = mapped.filter(pl.col("symbol") != pl.col("vendor_symbol"))
    if moved.is_empty():
        return actions, 0, 0
    leaving = moved.select(
        pl.col("vendor_symbol").alias("symbol"), *(c for c in key if c != "symbol")
    )
    staying = actions.join(leaving, on=key, how="anti")
    arriving = moved.drop("vendor_symbol").select(actions.columns)
    terms = [c for c in actions.columns if c not in {"seq", "cross_check"}]
    arriving = arriving.unique(terms, keep="first", maintain_order=True).join(
        staying, on=terms, how="anti", nulls_equal=True
    )
    copies = moved.height - arriving.height
    # Two distinct events can both have seq=0 under their old tickers.
    # Append arrivals after the last stored number of each affected group.
    group = key[:-1]
    last = (
        staying.join(arriving.select(group), on=group, how="semi")
        .group_by(group)
        .agg(pl.col("seq").max().alias("_last"))
    )
    arriving = (
        arriving.join(last, on=group, how="left")
        .sort(key)
        .with_columns(
            seq=(pl.col("_last").fill_null(-1) + pl.int_range(1, pl.len() + 1).over(group)).cast(
                actions.schema["seq"]
            )
        )
        .drop("_last")
    )
    result = pl.concat([staying, arriving]).sort(key)
    return result, arriving.height, copies


def _gathered(fetcher: Fetcher, source) -> pl.DataFrame:
    """The rows ``gather`` parsed. A failed page fails the whole window."""
    gaps = pl.DataFrame({"period": ["write"], "entity": [""]})
    gathered = gather(fetcher, source, gaps)
    if gathered.failed:
        raise gathered.failed[0]
    return gathered.rows


def _or_empty(rows: pl.DataFrame, parse) -> pl.DataFrame:
    return parse(b"{}") if rows.is_empty() else rows


def share_action(split_from: pl.Expr, split_to: pl.Expr) -> pl.Expr:
    """``split`` when shares are added, else ``reverse_split``."""
    return pl.when(split_to > split_from).then(pl.lit("split")).otherwise(pl.lit("reverse_split"))


def _splits(page: pl.DataFrame) -> pl.DataFrame:
    kept = page.filter(
        pl.col("split_from") > 0, pl.col("split_to") > 0, pl.col("split_from") != pl.col("split_to")
    )
    action = share_action(pl.col("split_from"), pl.col("split_to"))
    return kept.select(
        "vendor_symbol",
        "ex_date",
        action.alias("action_type"),
        "split_from",
        "split_to",
        pl.lit(None, dtype=pl.Float64).alias("cash"),
        pl.lit(None, dtype=pl.String).alias("currency"),
        action.alias("kind"),
        pl.lit(massive.NAME).alias("source"),
        "action_id",
    )


def dividend_kind(vendor: pl.Expr) -> pl.Expr:
    """``regular`` for Massive's ordinary dividend types (and none given), else ``special``."""
    return (
        pl.when(vendor.is_null() | vendor.is_in(REGULAR))
        .then(pl.lit("regular"))
        .otherwise(pl.lit("special"))
    )


def _dividends(page: pl.DataFrame) -> pl.DataFrame:
    kept = page.filter(pl.col("cash") > 0)
    return kept.select(
        "vendor_symbol",
        "ex_date",
        pl.lit("cash_dividend").alias("action_type"),
        pl.lit(None, dtype=pl.Float64).alias("split_from"),
        pl.lit(None, dtype=pl.Float64).alias("split_to"),
        "cash",
        "currency",
        dividend_kind(pl.col("kind")).alias("kind"),
        pl.lit(massive.NAME).alias("source"),
        "action_id",
    )


def drop_restated_spin_offs(events: pl.DataFrame) -> pl.DataFrame:
    """*events* without the Massive splits that restate a spin-off of the same ticker."""
    spins = events.filter(pl.col("action_type") == "spin_off").select(
        "symbol", pl.col("ex_date").alias("_spun")
    )
    if spins.is_empty():
        return events
    window = SPIN_OFF_WINDOW.days
    restated = (
        events.with_row_index("_event")
        .filter(pl.col("action_type") == "split", pl.col("source") != alpaca.NAME)
        .join(spins, on="symbol")
        .filter(((pl.col("ex_date") - pl.col("_spun")).dt.total_days().abs()) <= window)
        .select("_event")
        .unique()
    )
    return events.with_row_index("_event").join(restated, on="_event", how="anti").drop("_event")


def reconcile(events: pl.DataFrame) -> pl.DataFrame:
    """*events* with ``cross_check`` set on every split-family row Alpaca was asked about.

    A row of one source is paired with the other source's rows of the same
    ticker, the same direction and dates within ``CHECK_WINDOW``; the pair
    with the nearest ratio decides. ``both`` when the ratios agree within
    ``RATIO_TOLERANCE``, ``ratio_differs`` when not, ``unconfirmed`` for a
    Massive (or watchlist source) row without a pair and ``alpaca_only`` for an Alpaca
    one. A Massive row agreeing with an Alpaca stock dividend becomes a stock
    dividend. Rows before ``ALPACA_FLOOR`` or after Alpaca's last row, and
    every row when Alpaca reports no split-family row, have none. Computed afresh from
    the rows, so it gives the same answer run again.
    """
    family = pl.col("action_type").is_in(SHARE_ACTIONS)
    ratio = pl.col("split_to") / pl.col("split_from")
    base = (
        pl.when(family & (pl.col("source") != alpaca.NAME))
        .then(share_action(pl.col("split_from"), pl.col("split_to")))
        .otherwise(pl.col("action_type"))
    )
    events = events.with_columns(
        base.alias("action_type"),
        pl.when(family & pl.col("kind").is_in(SHARE_ACTIONS))
        .then(base)
        .otherwise(pl.col("kind"))
        .alias("kind"),
        pl.lit(None, dtype=pl.String).alias("cross_check"),
    )
    asked = events.filter(family, pl.col("source") == alpaca.NAME)
    if asked.is_empty():
        return events
    last = asked["ex_date"].max()
    indexed = events.with_row_index("_row")
    checked = indexed.filter(
        family, pl.col("ex_date") >= ALPACA_FLOOR, pl.col("ex_date") <= last
    ).with_columns(ratio.alias("_ratio"), (pl.col("source") == alpaca.NAME).alias("_alpaca"))
    pairs = (
        checked.select("_row", "symbol", "ex_date", "_ratio", "_alpaca")
        .join(
            checked.select(
                "symbol",
                pl.col("ex_date").alias("_other_date"),
                pl.col("_ratio").alias("_other_ratio"),
                pl.col("_alpaca").alias("_other_alpaca"),
                pl.col("action_type").alias("_other_action"),
            ),
            on="symbol",
        )
        .filter(
            pl.col("_alpaca") != pl.col("_other_alpaca"),
            (pl.col("ex_date") - pl.col("_other_date")).abs() <= CHECK_WINDOW,
            (pl.col("_ratio") > 1) == (pl.col("_other_ratio") > 1),
        )
        .with_columns((pl.col("_ratio") / pl.col("_other_ratio") - 1).abs().alias("_gap"))
        .sort("_gap")
        .unique("_row", keep="first")
    )
    found = checked.select("_row", "_alpaca").join(pairs.drop("_alpaca"), on="_row", how="left")
    agrees = pl.col("_gap") <= RATIO_TOLERANCE
    verdict = found.select(
        "_row",
        pl.when(agrees)
        .then(pl.lit("both"))
        .when(pl.col("_gap").is_not_null())
        .then(pl.lit("ratio_differs"))
        .when(pl.col("_alpaca"))
        .then(pl.lit("alpaca_only"))
        .otherwise(pl.lit("unconfirmed"))
        .alias("_check"),
        (agrees & ~pl.col("_alpaca") & (pl.col("_other_action") == "stock_dividend"))
        .fill_null(False)
        .alias("_stock_dividend"),
    )
    return (
        indexed.join(verdict, on="_row", how="left")
        .with_columns(
            pl.col("_check").alias("cross_check"),
            pl.when(pl.col("_stock_dividend"))
            .then(pl.lit("stock_dividend"))
            .otherwise(pl.col("action_type"))
            .alias("action_type"),
        )
        .with_columns(
            pl.when(pl.col("_stock_dividend") & pl.col("kind").is_in(["split", "reverse_split"]))
            .then(pl.lit("stock_dividend"))
            .otherwise(pl.col("kind"))
            .alias("kind")
        )
        .drop("_row", "_check", "_stock_dividend")
    )


def number(events: pl.DataFrame) -> pl.DataFrame:
    """One row per distinct event, ``seq`` counting those that share a key."""
    for column, dtype in SCHEMA.items():
        if column not in events.columns and column != "seq":
            events = events.with_columns(pl.lit(None, dtype=dtype).alias(column))
    events = reconcile(drop_restated_spin_offs(events))
    order = ["ex_date", "symbol", "action_type"]
    if "action_id" in events.columns:
        order.append("action_id")
    distinct = events.unique(
        [column for column in SCHEMA if column != "seq"], maintain_order=True
    ).sort(order)
    return (
        distinct.with_columns(
            pl.int_range(pl.len())
            .over("ex_date", "symbol", "action_type")
            .cast(pl.Int32)
            .alias("seq"),
        )
        .select(list(SCHEMA))
        .cast(SCHEMA)  # type: ignore[arg-type]
    )


def fetch(
    fetcher: Fetcher,
    history: pl.DataFrame,
    *,
    since: date | None = None,
    alpaca_since: date | None = None,
    alpaca_actions: bool | None = None,
    bars: Callable[[list[str]], pl.DataFrame] | None = None,
    progress: Callable[[str], None] = lambda _line: None,
) -> pl.DataFrame:
    """Every split, and every cash dividend and Alpaca action from *since* (2016 when not given).

    A dividend before the first stored bar changes no price this lake holds,
    so the first fetch does not ask for one. Pass *since* to fetch only what
    changed; the caller replaces the events on or after that day.
    *alpaca_since*, when given, asks Alpaca from that day instead, so its
    actions can be filled in once without asking Massive for everything
    again. Without Alpaca there are no spin-offs, mergers, rights or checks,
    and Massive's restated splits stay. *alpaca_actions* says whether to ask;
    left out, Alpaca is asked when the fetcher may ask it. *bars* settles whose
    a reused ticker's dividends are (:func:`dividends_on`).
    """
    if alpaca_actions is None:
        alpaca_actions = alpaca.NAME in fetcher.policies
    dividend_since = since or DIVIDEND_FLOOR
    frames = []
    if alpaca_actions:
        start = max(alpaca_since or since or ALPACA_FLOOR, ALPACA_FLOOR)
        end = date.today() + timedelta(days=90)
        found = _or_empty(_gathered(fetcher, Actions(start, end)), parse_actions)
        frames.append(found.with_columns(pl.lit(alpaca.NAME).alias("source")))
        counts = found.group_by("action_type").len().sort("action_type").rows()
        progress(
            f"Alpaca actions from {start}: "
            + (", ".join(f"{count} {action}" for action, count in counts) or "none")
        )
    splits = _splits(_or_empty(_gathered(fetcher, Splits(since, progress)), parse_splits))
    dividends = _dividends(
        _or_empty(_gathered(fetcher, Dividends(dividend_since, progress)), parse_dividends)
    )
    massive_events = [
        tickers_on(history, splits),
        dividends_on(fetcher, history, dividends, bars, alpaca_actions),
    ]
    actions = number(pl.concat([*massive_events, *frames], how="diagonal"))
    if dividend_since <= notices.EX_DATE:
        return notices.supplement(actions, history)
    return actions


def merge(
    stored: pl.DataFrame, fresh: pl.DataFrame, since: date, alpaca_since: date | None = None
) -> pl.DataFrame:
    """*stored* before the window each source was asked for, plus *fresh*, numbered again.

    Massive's window starts at *since*, Alpaca's at *alpaca_since* (*since*
    when not given).
    """
    alpaca_from = alpaca_since or since
    before = (
        pl.when(pl.col("source") == alpaca.NAME)
        .then(pl.col("ex_date") < alpaca_from)
        .otherwise(pl.col("ex_date") < since)
    )
    kept = stored.filter(before).drop("seq")
    return number(pl.concat([kept, fresh.drop("seq")], how="diagonal"))


def checks(actions: pl.DataFrame) -> dict[str, int]:
    """How many split-family rows of each source carry each ``cross_check``."""
    found = actions.filter(pl.col("cross_check").is_not_null())
    return {
        f"{source}:{check}": count
        for source, check, count in found.group_by("source", "cross_check")
        .len()
        .sort("source", "cross_check")
        .rows()
    }
