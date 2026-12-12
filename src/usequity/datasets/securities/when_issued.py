"""When-issued lines: a ticker with a ``w`` suffix trades a security before it is issued.

Name changes write the same line ``.WI`` (when issued) or ``.WD`` (when
distributed): ``BBWI.WI`` before ``BBWI``, ``ENOV.WI`` before ``ENOV``.

``AFIw`` trades the shares a spin-off, a merger or a split will issue, beside
``AFI``'s regular-way trading, until the issue. The reference list gives each
such ticker a record of its own, so it was a security of its own that was
later "delisted". It is the security its regular ticker holds once the
when-issued trading ends: its interval in ``security_attributes`` takes that
security's identifier, with ``line`` ``when_issued``. Reads by security leave
its rows out (:data:`usequity.intervals.IDENTITY` skips the line), so a
security never has two bars on one day; it makes no delisting event.
"""

from __future__ import annotations

from datetime import date, timedelta

import polars as pl

#: A when-issued ticker: an issue's ticker (upper case, maybe a class or rights suffix)
#: followed by ``w``, or by ``.WI`` or ``.WD`` as name changes write it.
PATTERN = r"^[A-Z][A-Z.]*[a-z]?w$|^[A-Z][A-Z.]*\.W[ID]$"
#: What the regular ticker is without.
SUFFIX = r"(w|\.W[ID])$"
REGULAR, WHEN_ISSUED = "regular", "when_issued"
_NEVER = date(9999, 12, 31)


def fold(
    attributes: pl.DataFrame, securities: pl.DataFrame
) -> tuple[pl.DataFrame, pl.DataFrame, int]:
    """*attributes* with ``line`` and each when-issued interval given to its security;
    *securities* without the securities that only held such a ticker.

    The security is the one holding the ticker without ``w`` on the day after
    the when-issued trading ended, or, while it still runs, the ticker's
    latest holder. A line whose regular ticker nobody holds keeps its own
    security. Returns both and how many intervals moved.
    """
    lined = attributes.with_columns(
        pl.when(pl.col("symbol").str.contains(PATTERN))
        .then(pl.lit(WHEN_ISSUED))
        .otherwise(pl.lit(REGULAR))
        .alias("line")
    )
    issued = lined.filter(pl.col("line") == WHEN_ISSUED).with_row_index("_row")
    if issued.is_empty():
        return lined, securities, 0
    regular = lined.filter(pl.col("line") == REGULAR).select(
        pl.col("symbol").alias("_base"),
        pl.col("start_date").alias("_start"),
        pl.col("end_date").alias("_end"),
        pl.col("security_id").alias("_owner"),
    )
    asked = issued.select(
        "_row",
        pl.col("symbol").str.replace(SUFFIX, "").alias("_base"),
        (pl.col("end_date") + timedelta(days=1)).alias("_day"),
    )
    candidates = asked.join(regular, on="_base")
    on_day = candidates.filter(
        pl.col("_day").is_not_null()
        & (pl.col("_start").is_null() | (pl.col("_start") <= pl.col("_day")))
        & (pl.col("_end").is_null() | (pl.col("_end") >= pl.col("_day")))
    )
    latest = (
        candidates.filter(pl.col("_day").is_null())
        .sort(pl.col("_end").fill_null(_NEVER))
        .group_by("_row", maintain_order=True)
        .last()
    )
    owners = pl.concat([on_day.select("_row", "_owner"), latest.select("_row", "_owner")]).unique(
        "_row", keep="first"
    )
    moved = issued.join(owners, on="_row", how="left").with_columns(
        pl.coalesce("_owner", "security_id").alias("security_id"),
        # The line went on as the regular ticker: it ended, the security did not.
        pl.when(pl.col("_owner").is_null())
        .then(pl.col("status"))
        .when(pl.col("end_date").is_null())
        .then(pl.lit("listed"))
        .otherwise(pl.lit("renamed"))
        .alias("status"),
    )
    count = moved.filter(pl.col("_owner").is_not_null()).height
    out = pl.concat(
        [lined.filter(pl.col("line") == REGULAR), moved.drop("_row", "_owner")],
        how="vertical_relaxed",
    ).sort("symbol", pl.col("start_date"), nulls_last=False)
    kept = securities.filter(pl.col("security_id").is_in(out["security_id"].unique().to_list()))
    return out, kept, count
