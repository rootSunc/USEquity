from __future__ import annotations

from equitylake_core.spec import DatasetSpec, Rule

SPEC = DatasetSpec(
    name="financial_facts",
    description=(
        "Every XBRL fact an issuer reported without dimensions (no segment or share-class "
        "breakdowns), once per filing that reported it: a comparative or restated number "
        "appears again under each later filing, so `filed` says what was known when. "
        "`fiscal_year`, `fiscal_period` and `form` describe the filing, not the fact's "
        "period. Values are as reported: no scaling, no sign changes."
    ),
    columns={
        "cik": "VARCHAR",
        "accession": "VARCHAR",
        # us-gaap, ifrs-full, dei, srt, ...
        "taxonomy": "VARCHAR",
        "concept": "VARCHAR",
        # USD, shares, USD/shares, pure, ...
        "unit": "VARCHAR",
        # Null for a value at a moment (a balance), set for one over a period.
        "period_start": "DATE",
        "period_end": "DATE",
        # Length of the period in days, both ends included; 0 for a moment.
        "days": "INTEGER",
        "value": "DOUBLE",
        "fiscal_year": "INTEGER",
        "fiscal_period": "VARCHAR",
        "form": "VARCHAR",
        "filed": "DATE",
        # SEC's calendar frame (CY2024Q3, CY2024Q3I), on the one fact it chose for it.
        "frame": "VARCHAR",
        "source": "VARCHAR",
    },
    key=("cik", "accession", "taxonomy", "concept", "unit", "period_end", "days"),
    time="filed",
    partition="year",
    sort=("cik", "concept", "period_end", "filed"),
    rules=(
        Rule("days_not_negative", "days >= 0"),
        Rule("period_fits_its_days", "(days = 0) = (period_start IS NULL)"),
    ),
)
