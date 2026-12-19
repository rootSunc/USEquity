"""industry_classification: intervals that grow from the day the lake first saw each code."""

from __future__ import annotations

from datetime import date

import polars as pl

from usequity.datasets.industry_classification import advance
from usequity.datasets.industry_classification.derive import SCHEMA

D1, D2, D3 = date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 9)


def _issuers(*rows) -> pl.DataFrame:
    return pl.DataFrame(
        rows,
        schema={"cik": pl.String, "sic": pl.String, "sic_description": pl.String},
        orient="row",
    )


def test_a_code_is_first_seen_then_changed_and_a_rerun_changes_nothing():
    empty = pl.DataFrame(schema=SCHEMA)
    first = advance(empty, _issuers(("1", "7372", "Software"), ("2", None, None)), D1)
    assert first.select("cik", "sic", "start_date", "end_date", "start_basis").rows() == [
        ("1", "7372", D1, None, "first_seen")
    ]
    assert advance(first, _issuers(("1", "7372", "Software")), D2).equals(first)
    moved = advance(first, _issuers(("1", "3674", "Semiconductors")), D3)
    assert moved.select("sic", "start_date", "end_date", "start_basis").rows() == [
        ("7372", D1, date(2026, 12, 8), "first_seen"),
        ("3674", D3, None, "changed"),
    ]
    # An issuer no longer listed keeps its intervals open.
    assert advance(moved, _issuers(), date(2026, 12, 10)).equals(moved)
