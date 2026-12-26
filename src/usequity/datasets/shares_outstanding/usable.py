"""Share counts a price can be multiplied by."""

from __future__ import annotations

import polars as pl

from usequity.datasets.shares_outstanding.spec import UNUSABLE


def flagged() -> pl.Expr:
    """Whether a count carries a flag that makes it unfit to value a security."""
    return pl.any_horizontal(
        pl.col("flags").list.contains(flag).fill_null(False) for flag in UNUSABLE
    )


def usable(shares: pl.DataFrame) -> pl.DataFrame:
    """*shares* without unfit counts, in listed securities rather than counted shares.

    Rows written before ``shares_per_security`` existed read as null and are taken
    as one share each; since then a null on a tied row always comes with a flag.

    A cover states the depositary ratio as of its filing, months after the count's
    own date for an annual report. A ratio change in between is a split of the
    listed security that the stated ratio already includes, so such a count is
    dated by its filing and later splits alone restate it.
    """
    if "flags" in shares.columns:
        shares = shares.filter(~flagged())
    if "shares_per_security" in shares.columns:
        ratio = pl.col("shares_per_security").fill_null(1.0)
        shares = shares.with_columns(pl.col("shares") / ratio)
        if "as_of_date" in shares.columns:
            shares = shares.with_columns(
                pl.when(ratio != 1).then("filed").otherwise("as_of_date").alias("as_of_date")
            )
    return shares
