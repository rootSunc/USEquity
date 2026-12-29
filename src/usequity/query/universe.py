"""Point-in-time membership, computed from what the lake already stores.

Four built-in pools, named so a result can be reproduced:

* ``listed_common`` — the ``security_attributes`` intervals of securities
  whose latest type is ``CS``. Measured 2026-12-02: 10,920 of 35,467 securities.
* ``listed_etf`` — the same for type ``ETF`` (7,233 that day).
* ``liquid`` — on each session, the ``LIQUID_COUNT`` securities with the largest
  dollar volume (close times volume) over the previous ``TRAILING`` sessions,
  not including the session itself, so a day's own bar does not decide whether
  the day is in the pool. Use the regular symbol on the selection day.
  Ties break by that symbol. The first session has no membership.
* ``market_cap`` — on each session, the ``CAP_COUNT`` common stocks with the
  largest market value: the previous session's close times the latest share
  count filed before the session (``shares_outstanding``, at most ``CAP_AGE``
  days old), restated in the previous close's share units. Each share class
  counts on its own (GOOGL and GOOG). Ties break by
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

from usequity.calendar import EASTERN
from usequity.datasets.adj_factors.spec import SPLIT_INFERRED
from usequity.datasets.shares_outstanding.usable import usable

LISTED_COMMON = "listed_common"
LISTED_ETF = "listed_etf"
LIQUID = "liquid"
LIQUID_COMMON = "liquid_common"
MARKET_CAP = "market_cap"
NAMES = frozenset({LISTED_COMMON, LISTED_ETF, LIQUID, LIQUID_COMMON, MARKET_CAP})
TYPES = {LISTED_COMMON: frozenset({"CS"}), LISTED_ETF: frozenset({"ETF"})}

# The market reader, contracts and receipts share these lookup tables.
INPUTS = {
    LISTED_COMMON: ("security_attributes", "securities"),
    LISTED_ETF: ("security_attributes", "securities"),
    LIQUID: ("security_attributes", "trading_calendar", "daily_bars"),
    LIQUID_COMMON: ("security_attributes", "securities", "trading_calendar", "daily_bars"),
    MARKET_CAP: (
        "security_attributes",
        "securities",
        "trading_calendar",
        "daily_bars",
        "shares_outstanding",
        "adj_factors",
    ),
}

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
    factors: pl.DataFrame | None = None,
    trailing: int = TRAILING,
    count: int | None = None,
) -> pl.DataFrame:
    """``symbol``, ``start_date``, ``end_date`` (null end: still in) for *name*.

    ``market_cap`` also needs *shares*: ``security_id``, ``filed``, ``as_of_date``,
    ``shares``, and share changes from *factors*. Its *bars* need ``close`` only.
    """
    if name not in NAMES:
        known = ", ".join(sorted(NAMES))
        raise ValueError(f"unknown universe {name!r}; known: {known}")
    if name in TYPES:
        return _by_type(securities, history, TYPES[name])
    if bars is None or sessions is None:
        raise ValueError(f"{name} is computed from daily bars and the session list")
    if name == LIQUID:
        return _liquid(bars, history, sessions, trailing, LIQUID_COUNT if count is None else count)
    if name == LIQUID_COMMON:
        return _liquid(
            bars,
            history,
            sessions,
            trailing,
            LIQUID_COUNT if count is None else count,
            securities=securities,
            types=TYPES[LISTED_COMMON],
        )
    if shares is None:
        raise ValueError("market_cap is computed from shares_outstanding")
    return _market_cap(
        bars, sessions, shares, securities, history, CAP_COUNT if count is None else count, factors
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
    factors: pl.DataFrame | None = None,
    trailing: int = TRAILING,
    count: int | None = None,
) -> pl.DataFrame:
    """The core ``Universe.members`` frame: ``entity``, ``first``, ``last``."""
    if name in (LIQUID, LIQUID_COMMON) and sessions is not None:
        ordered = sorted(set(sessions))
        warm = bar_start(ordered, start, trailing)
        sessions = [d for d in ordered if warm <= d <= end]
    found = spans(
        name,
        securities,
        history,
        bars=bars,
        sessions=sessions,
        shares=shares,
        factors=factors,
        trailing=trailing,
        count=count,
    )
    if found.is_empty():
        return pl.DataFrame(schema=_MEMBERS)
    overlapping = found.filter(
        (pl.col("start_date").is_null() | (pl.col("start_date") <= end))
        & (pl.col("end_date").is_null() | (pl.col("end_date") >= start))
    )
    if name in (LIQUID, LIQUID_COMMON):
        # Keep the warm-up out of the public interval, even over a weekend.
        first = next((day for day in sessions if day >= start), None)
        if first is None:
            return pl.DataFrame(schema=_MEMBERS)
        overlapping = overlapping.with_columns(pl.col("start_date").clip(lower_bound=first))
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


def _liquid(
    bars: pl.DataFrame,
    history: pl.DataFrame,
    sessions: list[date],
    trailing: int,
    count: int,
    *,
    securities: pl.DataFrame | None = None,
    types: frozenset[str] | None = None,
) -> pl.DataFrame:
    """Rank regular lines by security, including days that have no bar of their own."""
    empty = pl.DataFrame(schema=_SPANS)
    if not sessions or bars.is_empty() or trailing < 1 or count < 1:
        return empty
    calendar = pl.Series("trade_date", sorted(set(sessions)), dtype=pl.Date)
    dollars = (
        bars.select("trade_date", "symbol", (pl.col("close") * pl.col("volume")).alias("dollar"))
        .drop_nulls()
        .filter(pl.col("trade_date").is_in(calendar.implode()))
        .sort("trade_date")
    )
    if dollars.is_empty():
        return empty
    if types is not None:
        if securities is None or securities.is_empty() or history.is_empty():
            return empty
        ids = securities.filter(pl.col("asset_type").is_in(list(types)))["security_id"].to_list()
        held = (
            _regular(history)
            .filter(pl.col("security_id").is_in(ids))
            .select("symbol", "start_date", "end_date", owner=pl.lit("id:") + pl.col("security_id"))
            .with_columns(pl.col("owner").rank("dense"))
        )
        if held.is_empty():
            return empty
    else:
        held = _liquid_lines(dollars, history)
    # A long read keeps only one year of candidate sessions and its warm-up in memory.
    dates = dollars["trade_date"]
    first = calendar.search_sorted(dates[0]) + 1
    stop = min(len(calendar), calendar.search_sorted(dates[-1]) + trailing + 1)
    picked = []
    for left in range(first, stop, 252):
        right = min(left + 252, stop)
        warm = max(0, left - trailing)
        lo = dates.search_sorted(calendar[warm])
        hi = dates.search_sorted(calendar[right - 1])
        if lo < hi:
            picked.append(
                _liquid_window(
                    dollars[lo:hi], held, calendar[warm:right], left - warm, trailing, count
                )
            )
    if not picked:
        return empty
    return _runs(pl.concat(picked), {day: i for i, day in enumerate(calendar)})


def _liquid_lines(bars: pl.DataFrame, history: pl.DataFrame) -> pl.DataFrame:
    """A watchlist symbol absent from the entire directory has its own isolated key."""
    if history.is_empty():
        history = pl.DataFrame(schema={**_SPANS, "security_id": pl.String})
    unknown = (
        bars.select("symbol")
        .unique()
        .join(history.select("symbol"), on="symbol", how="anti")
        .with_columns(
            start_date=pl.lit(None, dtype=pl.Date),
            end_date=pl.lit(None, dtype=pl.Date),
            owner=pl.lit("ticker:") + pl.col("symbol"),
        )
    )
    known = (
        _regular(history)
        .drop_nulls(["security_id"])
        .select("symbol", "start_date", "end_date", owner=pl.lit("id:") + pl.col("security_id"))
    )
    # Integer keys keep the rolling window small.
    return pl.concat([known, unknown], how="vertical_relaxed").with_columns(
        pl.col("owner").rank("dense")
    )


def _liquid_window(
    dollars: pl.DataFrame,
    held: pl.DataFrame,
    calendar: pl.Series,
    first: int,
    trailing: int,
    count: int,
) -> pl.DataFrame:
    # Expand only active intervals. A missing bar occupies its session in the
    # calendar. A gap between intervals still consumes time in the RANGE window.
    opens = calendar.search_sorted(held["start_date"].fill_null(calendar[0]))
    closes = calendar.search_sorted(held["end_date"].fill_null(calendar[-1]), side="right")
    grid = (
        held.select("owner", "symbol", idx=pl.int_ranges(opens, closes))
        .explode("idx")
        .drop_nulls("idx")
        .with_columns(trade_date=pl.lit(calendar).gather("idx"))
        .join(dollars, on=["trade_date", "symbol"], how="left")
        .group_by("owner", "idx")
        .agg(
            pl.col("symbol").min(),
            pl.col("dollar").sum().alias("total"),
            pl.col("dollar").count().alias("observed"),
        )
        .sort("owner", "idx")
    )
    scores = grid.rolling("idx", period=f"{trailing}i", closed="left", group_by="owner").agg(
        pl.col("total").sum(), pl.col("observed").sum()
    )
    return (
        scores.with_columns(grid["symbol"])
        .filter((pl.col("idx") >= first) & (pl.col("observed") > 0))
        .sort(["idx", "total", "symbol"], descending=[False, True, False])
        .group_by("idx", maintain_order=True)
        .head(count)
        .select("symbol", trade_date=pl.lit(calendar).gather("idx"))
    )


def _covers(day: str) -> pl.Expr:
    """The interval (``start_date``, ``end_date``) covers the column *day*."""
    return (pl.col("start_date").is_null() | (pl.col("start_date") <= pl.col(day))) & (
        pl.col("end_date").is_null() | (pl.col("end_date") >= pl.col(day))
    )


def _counts(shares: pl.DataFrame) -> pl.DataFrame:
    """Make a count usable after both filing and acceptance, keeping its original basis.

    Counts in the wrong unit and depositary shares of an unknown ratio are left
    out, so an earlier good count stays in use (:mod:`usequity.datasets.shares_outstanding`).
    """
    shares = usable(shares)
    known = pl.col("filed")
    if "accepted_at" in shares.columns:
        shares = shares.drop_nulls("accepted_at")
        accepted = (
            pl.col("accepted_at")
            .cast(pl.Datetime("us", "UTC"))
            .dt.convert_time_zone(str(EASTERN))
            .dt.date()
        )
        known = pl.max_horizontal(known, accepted)
    ties = [c for c in ("accepted_at", "accession", "share_class") if c in shares.columns]
    return (
        shares.drop_nulls(["security_id", "filed", "shares"])
        .with_columns(known=known)
        .sort("security_id", "known", "filed", "as_of_date", *ties, nulls_last=False)
        .unique(["security_id", "known"], keep="last")
        .select("security_id", "known", "filed", "shares", base=pl.coalesce("as_of_date", "filed"))
        .sort("known")
    )


def _restated(
    valued: pl.DataFrame, held: pl.DataFrame, factors: pl.DataFrame | None
) -> pl.DataFrame:
    """Carry each filed count from its measurement date through the previous close.

    Map the factor at its own date, so renames carry through and ticker reuse
    does not. Inferred ratios depend on later evidence and are estimates.
    """
    if factors is None or factors.is_empty() or valued.is_empty():
        return valued
    changes = factors.filter(pl.col("share_factor") != 1)
    if "flags" in changes.columns:
        changes = changes.filter(~pl.col("flags").list.contains(SPLIT_INFERRED).fill_null(False))
    changes = (
        changes.join(held, on="symbol")
        .filter(_covers("ex_date"))
        .select("security_id", "ex_date", "share_factor")
    )
    if changes.is_empty():
        return valued
    keys = ["trade_date", "security_id"]
    impacts = (
        valued.select(*keys, "prev", "base")
        .join(changes, on="security_id")
        .filter(pl.col("ex_date") > pl.col("base"), pl.col("ex_date") <= pl.col("prev"))
        .unique()
        .group_by(keys)
        .agg(pl.col("share_factor").product())
    )
    return (
        valued.join(impacts, on=keys, how="left")
        .with_columns(shares=pl.col("shares") / pl.col("share_factor").fill_null(1.0))
        .drop("share_factor")
    )


def _market_cap(
    bars: pl.DataFrame,
    sessions: list[date],
    shares: pl.DataFrame,
    securities: pl.DataFrame,
    history: pl.DataFrame,
    count: int,
    factors: pl.DataFrame | None,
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
        .select("trade_date", "prev", "security_id", "close")
    )
    valued = (
        closes.sort("trade_date")
        .join_asof(
            _counts(shares),
            left_on="trade_date",
            right_on="known",
            by="security_id",
            strategy="backward",
            allow_exact_matches=False,
            check_sortedness=False,
        )
        .filter((pl.col("trade_date") - pl.col("filed")).dt.total_days() <= CAP_AGE)
    )
    valued = (
        _restated(valued, held, factors)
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
