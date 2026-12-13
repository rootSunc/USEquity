"""Point-in-time membership, computed from what the lake already stores.

Four built-in pools, named so a result can be reproduced:

* ``listed_common`` — the ``security_attributes`` intervals of securities
  whose latest type is ``CS``. Measured 2026-12-02: 10,920 of 35,467 securities.
* ``listed_etf`` — the same for type ``ETF`` (7,233 that day).
* ``liquid`` — on each session, the ``LIQUID_COUNT`` symbols with the largest
  dollar volume (close times volume) over the previous ``TRAILING`` sessions,
  not including the session itself, so a day's own bar does not decide whether
  the day is in the pool. Ties break by symbol. Before the first session there
  is no membership.
* ``market_cap`` — on each session, the ``CAP_COUNT`` common stocks with the
  largest market value: the previous session's close times the latest share
  count filed before the session (``shares_outstanding``, at most ``CAP_AGE``
  days old). Each share class counts on its own (GOOGL and GOOG). Ties break by
  symbol.

Every membership is decided by what was known before the session: the trailing
bars, the previous close, a share count already filed. Type is the security's
latest type: the reference list keeps no history of it, and it hardly changes
(one of 21,207 securities with a FIGI in 13 days, measured 2026-12-09). The
vendor gives no type to many delisted securities; the identity step types those
it can read as common stock (``type_basis`` name), so the pools are not left
with the survivors only. A ticker reused by another security is in the pool
only on the days its interval covers.
"""

from __future__ import annotations

from datetime import date

import polars as pl

LISTED_COMMON = "listed_common"
LISTED_ETF = "listed_etf"
LIQUID = "liquid"
MARKET_CAP = "market_cap"
NAMES = frozenset({LISTED_COMMON, LISTED_ETF, LIQUID, MARKET_CAP})
TYPES = {LISTED_COMMON: frozenset({"CS"}), LISTED_ETF: frozenset({"ETF"})}

#: Sessions of dollar volume strictly before the day being judged.
TRAILING = 21
#: How many symbols that trailing dollar volume keeps.
LIQUID_COUNT = 1000
#: How many common stocks the market value keeps.
CAP_COUNT = 1000
#: Days a share count stays usable: a quarterly filer refreshes it within about 135, an
#: annual one (20-F, 40-F) within about 365.
CAP_AGE = 400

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
    shares: pl.DataFrame | None = None,
    trailing: int = TRAILING,
    count: int | None = None,
) -> pl.DataFrame:
    """``symbol``, ``start_date``, ``end_date`` (null end: still in) for *name*.

    ``market_cap`` also needs *shares*: ``security_id``, ``filed``, ``as_of_date``,
    ``shares``; its *bars* need ``close`` only.
    """
    if name not in NAMES:
        known = ", ".join(sorted(NAMES))
        raise ValueError(f"unknown universe {name!r}; known: {known}")
    if name in TYPES:
        return _by_type(securities, history, TYPES[name])
    if bars is None or sessions is None:
        raise ValueError(f"{name} is computed from daily bars and the session list")
    if name == LIQUID:
        return _liquid(bars, sessions, trailing, LIQUID_COUNT if count is None else count)
    if shares is None:
        raise ValueError("market_cap is computed from shares_outstanding")
    return _market_cap(
        bars, sessions, shares, securities, history, CAP_COUNT if count is None else count
    )


def members(
    name: str,
    securities: pl.DataFrame,
    history: pl.DataFrame,
    start: date,
    end: date,
    *,
    bars: pl.DataFrame | None = None,
    sessions: list[date] | None = None,
    shares: pl.DataFrame | None = None,
    trailing: int = TRAILING,
    count: int | None = None,
) -> pl.DataFrame:
    """The core ``Universe.members`` frame: ``entity``, ``first``, ``last``."""
    found = spans(
        name,
        securities,
        history,
        bars=bars,
        sessions=sessions,
        shares=shares,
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


def _regular(history: pl.DataFrame) -> pl.DataFrame:
    if "line" not in history.columns:
        return history
    return history.filter(pl.col("line").is_null() | (pl.col("line") != "when_issued"))


def _by_type(
    securities: pl.DataFrame, history: pl.DataFrame, types: frozenset[str]
) -> pl.DataFrame:
    empty = pl.DataFrame(schema=_SPANS)
    if securities.is_empty() or history.is_empty():
        return empty
    ids = securities.filter(pl.col("asset_type").is_in(list(types)))["security_id"].to_list()
    return (
        _regular(history)
        .filter(pl.col("security_id").is_in(ids))
        .select("symbol", "start_date", "end_date")
    )


def _liquid(bars: pl.DataFrame, sessions: list[date], trailing: int, count: int) -> pl.DataFrame:
    empty = pl.DataFrame(schema=_SPANS)
    if not sessions or bars.is_empty() or trailing < 1 or count < 1:
        return empty
    days = sorted(set(sessions))
    index = {day: i for i, day in enumerate(days)}
    dollars = (
        bars.select("trade_date", "symbol", (pl.col("close") * pl.col("volume")).alias("dollar"))
        .drop_nulls(["trade_date", "symbol", "dollar"])
        .filter(pl.col("trade_date").is_in(days))
    )
    if dollars.is_empty():
        return empty
    chosen: list[tuple[str, date]] = []
    for at, day in enumerate(days):
        window = days[max(0, at - trailing) : at]
        if not window:
            continue
        top = (
            dollars.filter(pl.col("trade_date").is_in(window))
            .group_by("symbol")
            .agg(pl.col("dollar").sum())
            .sort(["dollar", "symbol"], descending=[True, False])
            .head(count)
        )
        chosen.extend((symbol, day) for symbol in top["symbol"].to_list())
    if not chosen:
        return empty
    picked = pl.DataFrame({"symbol": [s for s, _ in chosen], "trade_date": [d for _, d in chosen]})
    return _runs(picked, index)


def _covers(day: str) -> pl.Expr:
    """The interval (``start_date``, ``end_date``) covers the column *day*."""
    return (pl.col("start_date").is_null() | (pl.col("start_date") <= pl.col(day))) & (
        pl.col("end_date").is_null() | (pl.col("end_date") >= pl.col(day))
    )


def _market_cap(
    bars: pl.DataFrame,
    sessions: list[date],
    shares: pl.DataFrame,
    securities: pl.DataFrame,
    history: pl.DataFrame,
    count: int,
) -> pl.DataFrame:
    empty = pl.DataFrame(schema=_SPANS)
    days = sorted(set(sessions))
    if len(days) < 2 or bars.is_empty() or shares.is_empty() or count < 1:
        return empty
    index = {day: i for i, day in enumerate(days)}
    common = securities.filter(pl.col("asset_type") == "CS").select("security_id")
    held = (
        _regular(history)
        .join(common, on="security_id")
        .select("symbol", "security_id", "start_date", "end_date")
    )
    pairs = pl.DataFrame({"trade_date": days[1:], "prev": days[:-1]})
    closes = (
        bars.select("symbol", pl.col("trade_date").alias("prev"), "close")
        .drop_nulls()
        .join(pairs, on="prev")
        .join(held, on="symbol")
        .filter(_covers("prev"))
        .select("trade_date", "security_id", "close")
    )
    counts = (
        shares.drop_nulls(["security_id", "filed", "shares"])
        .sort("security_id", "filed", "as_of_date", nulls_last=False)
        .unique(["security_id", "filed"], keep="last")
        .select("security_id", "filed", "shares")
        .sort("filed")
    )
    valued = (
        closes.sort("trade_date")
        .join_asof(
            counts,
            left_on="trade_date",
            right_on="filed",
            by="security_id",
            strategy="backward",
            allow_exact_matches=False,
            check_sortedness=False,
        )
        .filter((pl.col("trade_date") - pl.col("filed")).dt.total_days() <= CAP_AGE)
        .with_columns(cap=pl.col("close") * pl.col("shares"))
        # The ticker it trades under on the session itself (a rename can fall on it).
        .join(held, on="security_id")
        .filter(_covers("trade_date"))
    )
    if valued.is_empty():
        return empty
    picked = (
        valued.sort(["trade_date", "cap", "symbol"], descending=[False, True, False])
        .group_by("trade_date", maintain_order=True)
        .head(count)
        .select("symbol", "trade_date")
    )
    return _runs(picked, index)


def _runs(picked: pl.DataFrame, index: dict[date, int]) -> pl.DataFrame:
    """Sessions in a pool, ``symbol`` and ``trade_date``, as runs of consecutive sessions."""
    ordered = picked.sort("symbol", "trade_date").with_columns(
        pl.col("trade_date").replace_strict(index).alias("idx")
    )
    opened = (pl.col("symbol") != pl.col("symbol").shift(1)) | (
        pl.col("idx") != pl.col("idx").shift(1) + 1
    )
    return (
        ordered.with_columns(opened.fill_null(True).cum_sum().alias("run"))
        .group_by("symbol", "run", maintain_order=True)
        .agg(
            pl.col("trade_date").min().alias("start_date"),
            pl.col("trade_date").max().alias("end_date"),
        )
        .select("symbol", "start_date", "end_date")
    )
