"""Flag suspect share counts using only evidence available at each filing."""

from __future__ import annotations

import polars as pl

#: Distances in log10 shares. An isolated change near 1,000 or larger
#: than 10^3.5 is suspect even when a split has masked the round factor.
UNIT_TOLERANCE = 0.1
#: The same for a rise, which an issue of shares in between can blur.
RISE_TOLERANCE = 0.2
EXTREME = 3.5
#: Confirmations must agree to within roughly a factor of two on the new scale.
AGREE = 0.3
#: Listed securities no first report can be believed to count: thousands were added
#: twice (BioNTech's first two annual reports say 227 and 242 billion).
FIRST_LIMIT = 5e10
_WHOLLY_OWNED = (1.0, 10.0, 100.0, 1000.0)


def known_at() -> pl.Expr:
    """Order filings by availability, including late acceptances and same-day amendments."""
    filed = pl.col("filed").cast(pl.Datetime).dt.replace_time_zone("America/New_York")
    return pl.max_horizontal(filed.dt.convert_time_zone("UTC"), pl.col("accepted_at"))


def errors(rows: pl.DataFrame) -> pl.Series:
    """Return row IDs to exclude without revising any previous decision.

    An isolated jump is suspect. Keep the last usable count as the reference,
    so a return to the old scale is immediately usable. A second filing can
    confirm a consolidation. Upward unit errors can persist for several
    quarters and dominate a capitalization ranking, so require three prior
    reports on the higher scale. An issue in between hides the round factor, so
    a rise is judged with :data:`RISE_TOLERANCE` (Carnival's 720 million to 932
    billion in 2021). The first count has no reference to test; one above
    :data:`FIRST_LIMIT` listed securities is left out until a report is not.
    The 1 to 1,000 shares a parent holds are not the count of a listed security
    (Corteva, Viatris and Smurfit Westrock reported 100 before their listing).
    """
    if "shares_per_security" not in rows.columns:
        rows = rows.with_columns(shares_per_security=pl.lit(None, dtype=pl.Float64))
    ordered = (
        rows.filter(
            pl.col("shares").is_finite(),
            pl.col("shares") > 0,
            # A wholly owned company may report just the shares its parent holds.
            ~pl.col("shares").is_in(_WHOLLY_OWNED),
        )
        .with_columns(
            _key=pl.coalesce("security_id", pl.col("cik") + "|" + pl.col("share_class")),
            _known=known_at(),
            _undated=pl.col("accepted_at").is_null(),
        )
        # Undated counts may be checked, but cannot inform a dated filing.
        .sort("_key", "_undated", "_known", "filed", "accepted_at", "accession", "share_class")
        .select(
            "_row",
            "_key",
            "_undated",
            pl.col("shares").log10(),
            (
                pl.col("security_id").is_not_null()
                & (pl.col("shares_per_security") == 1)
                & (pl.col("shares") > FIRST_LIMIT)
            )
            .fill_null(False)
            .alias("_vast"),
        )
    )
    wrong = []
    previous_key = None
    reference = pending = 0.0
    trusted = confirmations = 0
    for row, security, undated, level, vast in ordered.iter_rows():
        key = (security, undated)
        if key != previous_key:
            if vast:
                wrong.append(row)
                continue
            previous_key = key
            reference = level
            trusted = confirmations = 0
        change = level - reference
        # With just two reports the scale is especially uncertain.
        tolerance = RISE_TOLERANCE if change > 0 else UNIT_TOLERANCE
        if trusted == 1:
            tolerance = AGREE
        if abs(abs(change) - 3) <= tolerance or abs(change) > EXTREME:
            if abs(level - pending) > AGREE:
                confirmations = 0
            pending = level
            confirmations += 1
            if confirmations < (4 if change > 0 else 2):
                wrong.append(row)
                continue
            trusted = 0
        reference = level
        trusted += 1
        confirmations = 0
    held = rows.filter(pl.col("security_id").is_not_null() & pl.col("shares").is_in(_WHOLLY_OWNED))
    return pl.Series("_row", [*wrong, *held["_row"]], dtype=rows.schema["_row"])
