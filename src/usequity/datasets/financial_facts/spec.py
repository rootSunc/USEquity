from __future__ import annotations

from datetime import time, timedelta

from equitylake_core.coverage import Coverage
from equitylake_core.spec import DatasetSpec, Lookup, Rule

SPEC = DatasetSpec(
    name="financial_facts",
    description=(
        "Every XBRL fact an issuer reported without dimensions (no segment or share-class "
        "breakdowns), once per filing that reported it: a comparative or restated number "
        "appears again under each later filing, so `filed` says what was known when. "
        "`fiscal_year`, `fiscal_period` and `form` describe the filing, not the fact's "
        "period. A filing SEC's companyfacts leaves out is read from its own XBRL file, "
        "with no `frame`. Values are as reported: no scaling, no sign changes."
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
    # Kept current a day at a time: owed a refresh once a day has passed since the last.
    coverage=Coverage("day", by="write", lag=timedelta(days=1)),
    ready_at=time(6, 30),
    rules=(
        Rule("days_not_negative", "days >= 0"),
        Rule("period_fits_its_days", "(days = 0) = (period_start IS NULL)"),
    ),
    # Known when its filing was accepted; a fact whose filing `filings` lacks is never
    # known as of a moment. Every filing's figure is its own row: a read keeps them all.
    available=Lookup("filings", ("cik", "accession"), "accepted_at"),
)
