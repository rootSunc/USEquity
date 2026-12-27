"""Counts a filer entered in the wrong unit: thousands, millions or billions off its other filings.

A cover's XBRL count can carry the wrong scale (``89,798`` thousand shares tagged
as 89.8 billion). The number alone cannot tell, so each count is compared with
the others filed for the same security or class:

* Two counts filed one after the other that differ by about 10^3, 10^6 or 10^9
  are on different *levels*. The level most counts are on is taken as right, and
  a count on another level is an error when it is also that far off the right
  ones nearest to it. A run of wrong filings is found as well as a single one.
* A change that never reverts can be real (a merger, a large reverse split), so
  one at either end of the series must be much closer to a power of 1,000.
* A count far off the ones on both sides, which agree with each other, is an
  error whatever the distance: dilution or a split can hide the round factor.

Counts of exactly 1, 10, 100 or 1,000 are left alone: a company bought whole
reports the few shares its parent holds.
"""

from __future__ import annotations

import polars as pl

#: Distance from a power of 1,000 (log10) of a change that later reverts, and of one that does not.
REVERTS = 0.3
STAYS = 0.1
#: How far off both neighbours a lone count must be, and how close those must be (log10).
SPIKE = 2.5
AGREE = 1.0
#: Right counts on each side a doubtful one is compared with.
NEAREST = 3
_WHOLLY_OWNED = (1.0, 10.0, 100.0, 1000.0)
_ORDER = ("_key", "filed", "accepted_at", "accession", "_row")


def _steps(change: pl.Expr, tolerance: float) -> pl.Expr:
    """How many powers of 1,000 a log10 *change* is, 0 when it is not close to any."""
    steps = (change / 3).round()
    return (
        pl.when((change - 3 * steps).abs() <= tolerance).then(steps).otherwise(0.0).fill_null(0.0)
    )


def errors(rows: pl.DataFrame) -> pl.Series:
    """``_row`` of each count in the wrong unit.

    *rows* has ``_row``, ``cik``, ``share_class``, ``security_id``, ``filed``,
    ``accepted_at``, ``accession`` and ``shares``.
    """
    log = pl.col("_log")
    counted = (
        rows.filter(pl.col("shares") > 0, ~pl.col("shares").is_in(_WHOLLY_OWNED))
        .with_columns(
            pl.coalesce("security_id", pl.col("cik") + "|" + pl.col("share_class")).alias("_key"),
            pl.col("shares").log10().alias("_log"),
        )
        .sort(_ORDER)
        .with_columns(
            _steps(log - log.shift(1).over("_key"), REVERTS).cum_sum().over("_key").alias("_level")
        )
    )
    levels = (
        counted.group_by("_key", "_level")
        .len()
        .rename({"len": "_level_len"})
        .with_columns((pl.col("_level_len") == pl.col("_level_len").max().over("_key")).alias("_most"))
        # Two levels with as many counts: neither can be called right.
        .with_columns((pl.col("_most").sum().over("_key") > 1).alias("_undecided"))
    )
    counted = counted.join(levels, on=["_key", "_level"]).sort(_ORDER)
    index = pl.int_range(pl.len()).over("_key")
    right = counted.filter("_most").select("_key", "_log", _at=index)
    counted = counted.with_columns(
        # Right counts filed before this one, so the nearest are the NEAREST on each side of it.
        (pl.col("_most").cum_sum() - pl.col("_most")).over("_key").alias("_before"),
        (pl.col("_level") == pl.col("_level").first()).over("_key").alias("_opens"),
        (pl.col("_level") == pl.col("_level").last()).over("_key").alias("_closes"),
    )
    doubtful = counted.filter(
        ~pl.col("_most"),
        ~pl.col("_undecided"),
        # A permanent shift confirmed across 2+ filings at the start or end of a
        # security's history (e.g. a 1,000:1 share consolidation) is not a unit typo.
        ~((pl.col("_opens") | pl.col("_closes")) & (pl.col("_level_len") >= 2)),
    )
    sides = (
        doubtful.select("_row", "_key", "_before", pl.col("_log").alias("_own"))
        .join(right, on="_key")
        .filter(
            pl.col("_at") >= pl.col("_before").cast(pl.Int64) - NEAREST,
            pl.col("_at") < pl.col("_before").cast(pl.Int64) + NEAREST,
        )
        .group_by("_row", pl.col("_at") < pl.col("_before"))
        .agg((pl.col("_own").first() - pl.col("_log").median()).alias("_off"))
    )
    off = doubtful.join(sides, on="_row").with_columns(
        # On an outermost level the change never reverts.
        pl.when(pl.col("_opens") | pl.col("_closes"))
        .then(_steps(pl.col("_off"), STAYS))
        .otherwise(_steps(pl.col("_off"), REVERTS))
        .alias("_steps")
    )
    wrong = off.filter(pl.col("_steps") != 0)["_row"]
    undecided = counted.filter(pl.col("_undecided") & pl.col("_most"))["_row"]
    # Without the errors found so far, or a good count between two of them would stand out.
    rest = counted.filter(~pl.col("_row").is_in(pl.concat([wrong, undecided]).implode()))
    before, after = log - log.shift(1).over("_key"), log - log.shift(-1).over("_key")
    spikes = rest.filter(
        (before.abs() > SPIKE)
        & (after.abs() > SPIKE)
        & (before.sign() == after.sign())
        & ((before - after).abs() < AGREE)
    )["_row"]
    return pl.concat([wrong, undecided, spikes]).unique()
