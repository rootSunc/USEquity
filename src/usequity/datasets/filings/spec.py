from __future__ import annotations

from datetime import time, timedelta

from equitylake_core.coverage import Coverage
from equitylake_core.spec import DatasetSpec, Rule

SPEC = DatasetSpec(
    name="filings",
    description=(
        "Every filing of an issuer in `issuers`, as EDGAR lists it under that issuer: annual "
        "and quarterly reports, current reports, ownership and proxy filings, prospectuses. "
        "A filing made jointly appears once per issuer. `accepted_at` is when EDGAR accepted "
        "it (UTC), the moment its contents could first be known."
    ),
    columns={
        "cik": "VARCHAR",
        "accession": "VARCHAR",
        "form": "VARCHAR",
        "filed": "DATE",
        "accepted_at": "TIMESTAMPTZ",
        # The period the filing reports on, when it has one.
        "report_date": "DATE",
        # 8-K item numbers, comma-separated ("2.02,9.01").
        "items": "VARCHAR",
        "primary_document": "VARCHAR",
        "is_xbrl": "BOOLEAN",
        "is_inline_xbrl": "BOOLEAN",
        "size": "BIGINT",
        "source": "VARCHAR",
    },
    key=("cik", "accession"),
    time="filed",
    partition="year",
    sort=("cik", "filed", "accession"),
    # Kept current a day at a time: owed a refresh once a day has passed since the last.
    coverage=Coverage("day", by="write", lag=timedelta(days=1)),
    ready_at=time(6, 30),
    rules=(Rule("cik_is_ten_digits", "length(cik) = 10"),),
    # Contents are public from acceptance, which can be the evening before `filed`
    # (after 17:30) or, rarely, days after it.
    available="accepted_at",
)
