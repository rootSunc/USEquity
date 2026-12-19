from __future__ import annotations

from equitylake_core.spec import DatasetSpec, Rule

from usequity.datasets.filing_events.items import EVENT_TYPES

SPEC = DatasetSpec(
    name="filing_events",
    description=(
        "One row per item of every Form 8-K (and 8-K/A) in `filings`: what the issuer "
        "reported, as an event type (earnings, bankruptcy, auditor_change, non_reliance, "
        "officer_director_change, acquisition_or_disposition, ...). `item` is as filed: "
        "1.01 to 9.01 from 2004-08-23, 1 to 13 before, both mapped onto one vocabulary. The "
        "exhibit-list items (9.01, legacy 7) are left out. `event_date` is the 8-K's date of "
        "the earliest event reported; `accepted_at` is when the market could know it."
    ),
    columns={
        "cik": "VARCHAR",
        "accession": "VARCHAR",
        "item": "VARCHAR",
        "event_type": "VARCHAR",
        "form": "VARCHAR",
        "event_date": "DATE",
        "filed": "DATE",
        "accepted_at": "TIMESTAMPTZ",
    },
    key=("cik", "accession", "item"),
    time="filed",
    partition="year",
    sort=("cik", "filed", "accession", "item"),
    rules=(
        Rule("cik_is_ten_digits", "length(cik) = 10"),
        Rule(
            "event_type_declared",
            "event_type IN (" + ", ".join(f"'{name}'" for name in sorted(EVENT_TYPES)) + ")",
        ),
    ),
    available="accepted_at",
)
