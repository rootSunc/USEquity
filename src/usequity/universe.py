"""Point-in-time membership, computed from what the lake already stores.

Three built-in pools, named so a result can be reproduced:

* ``listed_common`` — the ``security_attributes`` intervals of securities
  whose latest type is ``CS``. Measured 2026-12-02: 10,920 of 35,467 securities.
* ``listed_etf`` — the same for type ``ETF`` (7,233 that day).
* ``liquid`` — on each session, the ``LIQUID_COUNT`` symbols with the largest
  dollar volume (close times volume) over the previous ``TRAILING`` sessions,
  not including the session itself, so a day's own bar does not decide whether
  the day is in the pool. Ties break by symbol. Before the first session there
  is no membership.

Type is the security's latest type: the reference list does not keep a history
of it. A ticker reused by another security is in the pool only on the days
its interval covers.
"""

from __future__ import annotations

from datetime import date

import polars as pl

LISTED_COMMON = "listed_common"
LISTED_ETF = "listed_etf"
LIQUID = "liquid"
NAMES = frozenset({LISTED_COMMON, LISTED_ETF, LIQUID})
TYPES = {LISTED_COMMON: frozenset({"CS"}), LISTED_ETF: frozenset({"ETF"})}

#: Sessions of dollar volume strictly before the day being judged.
TRAILING = 21
#: How many symbols that trailing dollar volume keeps.
LIQUID_COUNT = 1000

_SPANS = {"symbol": pl.String, "start_date": pl.Date, "end_date": pl.Date}
_MEMBERS = {"entity": pl.String, "first": pl.Date, "last": pl.Date}


def bar_start(sessions: list[date], start: date | None, trailing: int = TRAILING) -> date | None:
    """The first session whose bars the trailing window of *start* can see."""
    if not sessions:
        return start
    if start is None:
        return sessions[0]
    earlier = [day for day in sessions if day < start]
    if not earlier:
        return start
    return earlier[-trailing] if len(earlier) >= trailing else earlier[0]


def spans(
    name: str,
    securities: pl.DataFrame,
    history: pl.DataFrame,
    *,
    bars: pl.DataFrame | None = None,
    sessions: list[date] | None = None,
    trailing: int = TRAILING,
    count: int = LIQUID_COUNT,
) -> pl.DataFrame:
    """``symbol``, ``start_date``, ``end_date`` (null end: still in) for *name*."""
    if name not in NAMES:
        known = ", ".join(sorted(NAMES))
        raise ValueError(f"unknown universe {name!r}; known: {known}")
    if name in TYPES:
        return _by_type(securities, history, TYPES[name])
    if bars is None or sessions is None:
        raise ValueError("liquid is computed from daily bars and the session list")
    return _liquid(bars, sessions, trailing, count)


def members(
    name: str,
    securities: pl.DataFrame,
    history: pl.DataFrame,
    start: date,
    end: date,
    *,
    bars: pl.DataFrame | None = None,
    sessions: list[date] | None = None,
    trailing: int = TRAILING,
    count: int = LIQUID_COUNT,
) -> pl.DataFrame:
    """The core ``Universe.members`` frame: ``entity``, ``first``, ``last``."""
    found = spans(
        name,
        securities,
        history,
        bars=bars,
        sessions=sessions,
        trailing=trailing,
        count=count,
    )
    if found.is_empty():
        return pl.DataFrame(schema=_MEMBERS)
    overlapping = found.filter(
        (pl.col("start_date").is_null() | (pl.col("start_date") <= end))
        & (pl.col("end_date").is_null() | (pl.col("end_date") >= start))
    )
    return overlapping.select(
        pl.col("symbol").alias("entity"),
        # An unknown start was in before the window: membership opens with it.
        pl.col("start_date").fill_null(start).alias("first"),
        pl.col("end_date").alias("last"),
    )


def _by_type(
    securities: pl.DataFrame, history: pl.DataFrame, types: frozenset[str]
) -> pl.DataFrame:
    empty = pl.DataFrame(schema=_SPANS)
    if securities.is_empty() or history.is_empty():
        return empty
    ids = securities.filter(pl.col("type").is_in(list(types)))["security_id"].to_list()
    regular = (
        pl.col("line").is_null() | (pl.col("line") != "when_issued")
        if "line" in history.columns
        else pl.lit(True)
    )
    return history.filter(pl.col("security_id").is_in(ids) & regular).select(
        "symbol", "start_date", "end_date"
    )


def _liquid(bars: pl.DataFrame, sessions: list[date], trailing: int, count: int) -> pl.DataFrame:
    empty = pl.DataFrame(schema=_SPANS)
    if not sessions or bars.is_empty() or trailing < 1 or count < 1:
        return empty
    days = sorted(set(sessions))
    index = {day: i for i, day in enumerate(days)}
    dollars = (
        bars.select("date", "symbol", (pl.col("close") * pl.col("volume")).alias("dollar"))
        .drop_nulls(["date", "symbol", "dollar"])
        .filter(pl.col("date").is_in(days))
    )
    if dollars.is_empty():
        return empty
    chosen: list[tuple[str, date]] = []
    for at, day in enumerate(days):
        window = days[max(0, at - trailing) : at]
        if not window:
            continue
        top = (
            dollars.filter(pl.col("date").is_in(window))
            .group_by("symbol")
            .agg(pl.col("dollar").sum())
            .sort(["dollar", "symbol"], descending=[True, False])
            .head(count)
        )
        chosen.extend((symbol, day) for symbol in top["symbol"].to_list())
    if not chosen:
        return empty
    picked = pl.DataFrame({"symbol": [s for s, _ in chosen], "date": [d for _, d in chosen]})
    ordered = picked.sort("symbol", "date").with_columns(
        pl.col("date").replace_strict(index).alias("idx")
    )
    opened = (pl.col("symbol") != pl.col("symbol").shift(1)) | (
        pl.col("idx") != pl.col("idx").shift(1) + 1
    )
    return (
        ordered.with_columns(opened.fill_null(True).cum_sum().alias("run"))
        .group_by("symbol", "run", maintain_order=True)
        .agg(pl.col("date").min().alias("start_date"), pl.col("date").max().alias("end_date"))
        .select("symbol", "start_date", "end_date")
    )
