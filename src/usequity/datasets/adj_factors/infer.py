"""Reverse splits no source records, inferred from the closes, volume and 8-K filings.

A reverse split multiplies the close by its ratio and divides the volume by
about as much. When neither vendor reports one, the close jumps on that
session and every earlier price is off by the ratio. A jump is inferred to be
a reverse split when all of these hold:

* the security is common stock or an ADR (a warrant's or right's price
  moves tenfold on its own);
* its close is at least :data:`JUMP` times its previous traded close, at
  most :data:`GAP_DAYS` before;
* no split counts on that session;
* the next traded close stays nearer the new level than the old (a print
  that falls back is a bad print, not a split);
* the median volume of the :data:`VOLUME_BARS` traded sessions from the
  jump on, against that of the ones before, is nearer the inverse of the
  jump than no change, on a log scale (a real jump trades more, not less).

With an 8-K item 5.03 (charter amendment) of the issuer's CIK within
:data:`FILED_DAYS` of the jump, a split of the ratio in :data:`RATIOS`
nearest the jump counts and is flagged ``split_inferred``. Without one the
session is only marked, ``suspected_unrecorded_split``. Only jumps up are
taken: a crash trades more, which looks like a forward split's volume.

Measured on a copy of the lake (2026-12-19): of the 1,851 reverse splits
of tenfold or more the vendors record, volume falls as the rule asks for
68% and an 8-K item 5.03 is within 30 days for 64%; of the 2,918 of
fivefold or more, the jump's nearest usual ratio is the recorded one for
half and median 4% off (the raw jump is 9% off: the session's own move).
Among the jumps no vendor records, the rule counts 4 (TST, SLRX, PSTI,
DPW in 2019) and marks 3, and leaves alone the 40-odd of stocks pumped on
rising volume.
"""

from __future__ import annotations

from itertools import pairwise

import polars as pl

from usequity.datasets.adj_factors.spec import SPLIT_INFERRED, SUSPECTED_UNRECORDED_SPLIT
from usequity.intervals import attach

#: A close this many times the previous traded one is a candidate.
JUMP = 10.0
#: The previous traded close is at most this many days before.
GAP_DAYS = 10
#: Traded sessions whose median volume is compared on each side of the jump.
VOLUME_BARS = 20
#: The fewest sessions on a side for its median to count.
VOLUME_MIN = 5
#: How far from the jump the 8-K item 5.03 may be filed, either way.
FILED_DAYS = 30
#: The security types whose jumps are read.
STOCKS = ("CS", "ADRC")
#: The usual reverse split ratios; an inferred split takes the one nearest the jump.
RATIOS = (
    2, 3, 4, 5, 6, 7, 8, 10, 12, 15, 20, 25, 30, 35, 40, 50, 60, 75, 80, 100, 150, 200,
    250, 300, 400, 500, 1000,
)  # fmt: skip
#: An 8-K item 5.03.
CHARTER_ITEM = "5.03"

JUMPS = {
    "security_id": pl.String,
    "symbol": pl.String,
    "trade_date": pl.Date,
    "close": pl.Float64,
    "prev_close": pl.Float64,
    "next_close": pl.Float64,
    "volume_before": pl.Float64,
    "volume_after": pl.Float64,
}
ROWS = {
    "ex_date": pl.Date,
    "symbol": pl.String,
    "share_factor": pl.Float64,
    "flags": pl.List(pl.String),
}


def jumps(bars: pl.DataFrame, history: pl.DataFrame) -> pl.DataFrame:
    """The candidate jumps of *bars* (``symbol``, ``trade_date``, ``close``, ``volume``).

    One row per traded session of a security whose close is at least
    :data:`JUMP` times its previous traded close, under any ticker it had, no
    more than :data:`GAP_DAYS` before; with the next traded close and the
    median volumes on each side. Bars no interval of *history* covers are left
    out: an inferred split needs a security to type and an issuer to ask.
    """
    traded = (
        bars.filter((pl.col("volume") > 0) & (pl.col("close") > 0))
        .select("symbol", "trade_date", "close", pl.col("volume").cast(pl.Float64))
        .sort("symbol", "trade_date")
    )
    if traded.is_empty():
        return pl.DataFrame(schema=JUMPS)
    # Only the securities that can have a jump are attached to their intervals: the
    # whole history is 27 million bars, the candidates' a few hundred thousand.
    kept = traded.join(_suspects(traded, history), on="symbol", how="semi")
    del traded
    owned = (
        attach(kept, history, "trade_date")
        .filter(pl.col("security_id").is_not_null())
        .sort("security_id", "trade_date", pl.col("volume"), descending=[False, False, True])
        .unique(["security_id", "trade_date"], keep="first", maintain_order=True)
    )
    by = "security_id"
    marked = owned.with_columns(
        pl.col("close").shift(1).over(by).alias("prev_close"),
        pl.col("trade_date").shift(1).over(by).alias("_prev_date"),
    )
    up = pl.col("close") >= JUMP * pl.col("prev_close")
    near = pl.col("trade_date") - pl.col("_prev_date") <= pl.duration(days=GAP_DAYS)
    hit = marked.filter(up & near).select(by).unique()
    if hit.is_empty():
        return pl.DataFrame(schema=JUMPS)
    series = marked.join(hit, on=by, how="semi")
    return (
        series.with_columns(
            pl.col("close").shift(-1).over(by).alias("next_close"),
            pl.col("volume")
            .rolling_median(VOLUME_BARS, min_samples=VOLUME_MIN)
            .shift(1)
            .over(by)
            .alias("volume_before"),
            pl.col("volume")
            .reverse()
            .rolling_median(VOLUME_BARS, min_samples=VOLUME_MIN)
            .reverse()
            .over(by)
            .alias("volume_after"),
        )
        .filter(up & near)
        .select(list(JUMPS))
        .cast(JUMPS)  # type: ignore[arg-type]
    )


def _suspects(traded: pl.DataFrame, history: pl.DataFrame) -> pl.DataFrame:
    """``symbol`` of every ticker a jump of a security can involve, and more.

    A security's two traded sessions in a row are either one ticker's two in
    a row, or the last under one ticker and the first under the next, where
    an interval of the security starts. Every ticker of a security with a
    jump of either kind is kept.
    """
    within = (
        traded.filter(
            (pl.col("close") >= JUMP * pl.col("close").shift(1).over("symbol"))
            & (
                pl.col("trade_date") - pl.col("trade_date").shift(1).over("symbol")
                <= pl.duration(days=GAP_DAYS)
            )
        )
        .select("symbol", "trade_date")
        .unique()
    )
    spans = history.select("security_id", "symbol", "start_date").sort(
        "security_id", "start_date", nulls_last=False
    )
    starts = spans.with_columns(
        pl.col("symbol").shift(1).over("security_id").alias("_before")
    ).filter(
        pl.col("start_date").is_not_null()
        & pl.col("_before").is_not_null()
        & (pl.col("_before") != pl.col("symbol"))
    )
    closes = traded.select("symbol", "trade_date", "close")
    first = starts.sort("symbol", "start_date").join_asof(
        closes.rename({"trade_date": "_first", "close": "_new"}),
        left_on="start_date",
        right_on="_first",
        by="symbol",
        strategy="forward",
        tolerance=f"{GAP_DAYS}d",
        check_sortedness=False,
    )
    last = (
        first.drop_nulls("_first")
        .with_columns((pl.col("start_date") - pl.duration(days=1)).alias("_eve"))
        .sort("_before", "_eve")
        .join_asof(
            closes.rename({"symbol": "_before", "trade_date": "_last", "close": "_old"}),
            left_on="_eve",
            right_on="_last",
            by="_before",
            strategy="backward",
            tolerance=f"{GAP_DAYS}d",
            check_sortedness=False,
        )
    )
    across = last.filter(pl.col("_new") >= JUMP * pl.col("_old")).select("security_id")
    jumped = pl.concat(
        [attach(within, history, "trade_date").select("security_id").drop_nulls(), across]
    ).unique()
    return pl.concat(
        [
            history.join(jumped, on="security_id", how="semi").select("symbol"),
            within.select("symbol"),
        ]
    ).unique()


def nearest_ratio(jump: pl.Expr) -> pl.Expr:
    """The ratio in :data:`RATIOS` nearest *jump* on a log scale."""
    best = pl.lit(float(RATIOS[0]))
    for low, high in pairwise(RATIOS):
        # Between two ratios the nearer in logs is decided at their geometric mean.
        best = pl.when(jump >= (low * high) ** 0.5).then(pl.lit(float(high))).otherwise(best)
    return best


def infer(
    found: pl.DataFrame,
    counted: pl.DataFrame,
    filings: pl.DataFrame,
    types: pl.DataFrame,
) -> pl.DataFrame:
    """``ex_date``, ``symbol``, ``share_factor`` and ``flags`` of the inferred and marked splits.

    *found* is :func:`jumps`; *counted* the ``symbol`` and ``ex_date`` of
    sessions on which a split already counts; *filings* the ``cik``,
    ``filed`` and ``items`` of 8-Ks; *types* ``security_id``, ``asset_type``
    and ``cik`` from ``securities``.
    """
    if found.is_empty():
        return pl.DataFrame(schema=ROWS)
    jump = pl.col("close") / pl.col("prev_close")
    volume = pl.col("volume_after") / pl.col("volume_before")
    stays = (pl.col("next_close") / pl.col("close")).log().abs() < (
        pl.col("next_close") / pl.col("prev_close")
    ).log().abs()
    thins = (volume * jump).log().abs() < volume.log().abs()
    candidates = (
        found.join(
            counted.select("symbol", pl.col("ex_date").alias("trade_date")).unique(),
            on=["symbol", "trade_date"],
            how="anti",
        )
        .join(
            types.filter(pl.col("asset_type").is_in(STOCKS)).select("security_id", "cik"),
            on="security_id",
        )
        .filter((stays & thins).fill_null(False))
    )
    if candidates.is_empty():
        return pl.DataFrame(schema=ROWS)
    charters = filings.filter(
        pl.col("items").str.contains(CHARTER_ITEM, literal=True).fill_null(False)
    ).select("cik", "filed")
    filed = (
        candidates.select("security_id", "trade_date", "cik")
        .join(charters, on="cik")
        .filter((pl.col("filed") - pl.col("trade_date")).dt.total_days().abs() <= FILED_DAYS)
        .select("security_id", "trade_date", pl.lit(True).alias("_filed"))
        .unique()
    )
    marked = candidates.join(filed, on=["security_id", "trade_date"], how="left").with_columns(
        pl.col("_filed").fill_null(False)
    )
    return (
        marked.select(
            pl.col("trade_date").alias("ex_date"),
            "symbol",
            pl.when(pl.col("_filed"))
            .then(nearest_ratio(jump))
            .otherwise(1.0)
            .alias("share_factor"),
            pl.when(pl.col("_filed"))
            .then(pl.lit([SPLIT_INFERRED]))
            .otherwise(pl.lit([SUSPECTED_UNRECORDED_SPLIT]))
            .alias("flags"),
        )
        .cast(ROWS)  # type: ignore[arg-type]
        .sort("ex_date", "symbol")
    )
