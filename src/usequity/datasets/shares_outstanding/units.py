"""Flag suspect share counts using only evidence available at each filing."""

from __future__ import annotations

import polars as pl

#: Distances in log10 shares. An isolated change near 1,000 or larger
#: than 10^3.5 is suspect even when a split has masked the round factor.
UNIT_TOLERANCE = 0.1
EXTREME = 3.5
#: Confirmations must agree to within roughly a factor of two on the new scale.
AGREE = 0.3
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
    reports on the higher scale. The first count has no reference to test.
    """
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
        .select("_row", "_key", "_undated", pl.col("shares").log10())
    )
    wrong = []
    previous_key = None
    reference = pending = 0.0
    trusted = confirmations = 0
    for row, security, undated, level in ordered.iter_rows():
        key = (security, undated)
        if key != previous_key:
            previous_key = key
            reference = level
            trusted = confirmations = 0
        change = level - reference
        # With just two reports the scale is especially uncertain.
        tolerance = AGREE if trusted == 1 else UNIT_TOLERANCE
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
    return pl.Series("_row", wrong, dtype=rows.schema["_row"])
