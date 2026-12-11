"""Splits and cash dividends from Massive, spin-offs from Alpaca, under the ticker of the ex-date.

Massive reports an event under the ticker it associates with the security now
(Anthem's 2005 split comes back as ELV, a ticker that did not exist then).
The bars are stored under the ticker of the day, so each event is rewritten
to the ticker its security used on the ex-date. A ticker the history does not
know is kept as the vendor spelled it. Alpaca reports spin-offs under the
tickers of the ex-date already.

Massive has no spin-offs; it restates one as a split whose ratio is the drop
in value (GE's GE HealthCare spin-off is a 1000:1281 split). Such a split is
not a change in the number of shares, so it is dropped wherever Alpaca has a
spin-off of the same ticker within ``SPIN_OFF_WINDOW``.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta

import polars as pl
from equitylake_core.source import Fetcher, gather

from usequity.datasets.corporate_actions.alpaca import SpinOffs, parse_spin_offs
from usequity.datasets.corporate_actions.massive import (
    Dividends,
    Splits,
    parse_dividends,
    parse_splits,
)
from usequity.intervals import attach
from usequity.sources import alpaca, massive

#: Dividends before the first stored bar cannot change a price we hold.
DIVIDEND_FLOOR = date(2016, 1, 1)
#: How far an incremental fetch overlaps what is already stored.
OVERLAP = timedelta(days=14)
#: Spin-offs Alpaca reports from this day on; the bars start in 2016.
SPIN_OFF_FLOOR = date(2016, 1, 1)
#: How far a Massive split may be from an Alpaca spin-off and still be its restatement.
SPIN_OFF_WINDOW = timedelta(days=3)

SCHEMA = {
    "ex_date": pl.Date,
    "symbol": pl.String,
    "action": pl.String,
    "seq": pl.Int32,
    "split_from": pl.Float64,
    "split_to": pl.Float64,
    "cash": pl.Float64,
    "currency": pl.String,
    "new_symbol": pl.String,
    "new_shares": pl.Float64,
    "kind": pl.String,
    "source": pl.String,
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
    return (
        indexed.join(found, on="_row", how="left")
        .with_columns(pl.coalesce("at_time", "vendor_symbol").alias("symbol"))
        .drop("_row", "at_time")
    )


def refile(actions: pl.DataFrame, history: pl.DataFrame) -> tuple[pl.DataFrame, int, int]:
    """*actions* with each row no interval covers moved to the ticker its symbol's
    security used on the ex-date (:func:`tickers_on`), as a fetch files it.

    Rows filed under a security's later ticker stay unidentified once
    intervals start when the ticker did. A moved row whose key is already
    stored under the right ticker is a copy of it and is dropped. Returns the
    actions, how many rows moved and how many copies were dropped.
    """
    key = ["ex_date", "symbol", "action", "seq"]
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
    copies = arriving.join(staying, on=key, how="semi").height
    arriving = arriving.join(staying, on=key, how="anti").unique(key, keep="first")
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


def _splits(page: pl.DataFrame) -> pl.DataFrame:
    kept = page.filter(pl.col("split_from") > 0, pl.col("split_to") > 0)
    return kept.select(
        "vendor_symbol",
        "ex_date",
        pl.lit("split").alias("action"),
        "split_from",
        "split_to",
        pl.lit(None, dtype=pl.Float64).alias("cash"),
        pl.lit(None, dtype=pl.String).alias("currency"),
        pl.lit("split").alias("kind"),
        pl.lit(massive.NAME).alias("source"),
        "action_id",
    )


def _dividends(page: pl.DataFrame) -> pl.DataFrame:
    kept = page.filter(pl.col("cash") > 0)
    return kept.select(
        "vendor_symbol",
        "ex_date",
        pl.lit("dividend").alias("action"),
        pl.lit(None, dtype=pl.Float64).alias("split_from"),
        pl.lit(None, dtype=pl.Float64).alias("split_to"),
        "cash",
        "currency",
        pl.col("kind").fill_null("cash"),
        pl.lit(massive.NAME).alias("source"),
        "action_id",
    )


def _spin_offs(page: pl.DataFrame) -> pl.DataFrame:
    return page.select(
        "symbol",
        "ex_date",
        pl.lit("spin_off").alias("action"),
        "new_symbol",
        "new_shares",
        pl.lit("spin_off").alias("kind"),
        pl.lit(alpaca.NAME).alias("source"),
        "action_id",
    )


def drop_restated_spin_offs(events: pl.DataFrame) -> pl.DataFrame:
    """*events* without the splits that restate a spin-off of the same ticker."""
    spins = events.filter(pl.col("action") == "spin_off").select(
        "symbol", pl.col("ex_date").alias("_spun")
    )
    if spins.is_empty():
        return events
    window = SPIN_OFF_WINDOW.days
    restated = (
        events.with_row_index("_event")
        .filter(pl.col("action") == "split")
        .join(spins, on="symbol")
        .filter(((pl.col("ex_date") - pl.col("_spun")).dt.total_days().abs()) <= window)
        .select("_event")
        .unique()
    )
    return events.with_row_index("_event").join(restated, on="_event", how="anti").drop("_event")


def number(events: pl.DataFrame) -> pl.DataFrame:
    """One row per distinct event, ``seq`` counting those that share a key."""
    for column, dtype in SCHEMA.items():
        if column not in events.columns and column != "seq":
            events = events.with_columns(pl.lit(None, dtype=dtype).alias(column))
    events = drop_restated_spin_offs(events)
    order = ["ex_date", "symbol", "action"]
    if "action_id" in events.columns:
        order.append("action_id")
    distinct = events.unique(
        [column for column in SCHEMA if column != "seq"], maintain_order=True
    ).sort(order)
    return (
        distinct.with_columns(
            pl.int_range(pl.len()).over("ex_date", "symbol", "action").cast(pl.Int32).alias("seq"),
        )
        .select(list(SCHEMA))
        .cast(SCHEMA)  # type: ignore[arg-type]
    )


def fetch(
    fetcher: Fetcher,
    history: pl.DataFrame,
    *,
    since: date | None = None,
    spin_offs: bool | None = None,
    progress: Callable[[str], None] = lambda _line: None,
) -> pl.DataFrame:
    """Every split, and every cash dividend and spin-off from *since* (2016 when not given).

    A dividend before the first stored bar changes no price this lake holds,
    so the first fetch does not ask for one. Pass *since* to fetch only what
    changed; the caller replaces the events on or after that day. Spin-offs
    need Alpaca; without it, Massive's restated splits stay. *spin_offs* says
    whether to ask; left out, Alpaca is asked when the fetcher may ask it.
    """
    if spin_offs is None:
        spin_offs = alpaca.NAME in fetcher.policies
    dividend_since = since or DIVIDEND_FLOOR
    frames = []
    if spin_offs:
        start = max(since or SPIN_OFF_FLOOR, SPIN_OFF_FLOOR)
        end = date.today() + timedelta(days=90)
        spun = _or_empty(_gathered(fetcher, SpinOffs(start, end)), parse_spin_offs)
        frames.append(_spin_offs(spun))
        progress(f"spin-offs: {frames[-1].height} from Alpaca")
    massive_events = pl.concat(
        [
            _splits(_or_empty(_gathered(fetcher, Splits(since, progress)), parse_splits)),
            _dividends(
                _or_empty(_gathered(fetcher, Dividends(dividend_since, progress)), parse_dividends)
            ),
        ]
    )
    return number(pl.concat([tickers_on(history, massive_events), *frames], how="diagonal"))


def merge(stored: pl.DataFrame, fresh: pl.DataFrame, since: date) -> pl.DataFrame:
    """*stored* before *since*, plus *fresh*, with ``seq`` assigned again over the join."""
    kept = stored.filter(pl.col("ex_date") < since).drop("seq")
    return number(pl.concat([kept, fresh.drop("seq")], how="diagonal"))
