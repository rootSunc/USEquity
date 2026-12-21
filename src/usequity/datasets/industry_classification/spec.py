from __future__ import annotations

from datetime import time, timedelta

from equitylake_core.coverage import Coverage
from equitylake_core.spec import DatasetSpec, Rule

#: ``first_seen``: the code held from at least ``start_date``, earlier unknown.
#: ``changed``: the code changed after the previous interval's last day.
START_BASES = ("first_seen", "changed")

SPEC = DatasetSpec(
    name="industry_classification",
    description=(
        "Each issuer's SEC industry code (SIC) over time, as intervals: the code SEC "
        "assigned, from the first day this lake saw it to the last. SEC publishes only the "
        "current code, so the history starts when the lake started following the issuer "
        "(`start_basis` = first_seen: held from at least then, earlier unknown) and grows "
        "from there; a change is seen when the issuer next files (`changed`). For an "
        "industry on a day before the first interval, the earliest code is a guess, not a "
        "fact. GICS and NAICS are not published by SEC."
    ),
    columns={
        "cik": "VARCHAR",
        "sic": "VARCHAR",
        "sic_description": "VARCHAR",
        "start_date": "DATE",
        # The last day the code was seen; empty while it is current.
        "end_date": "DATE",
        "start_basis": "VARCHAR",
        "source": "VARCHAR",
    },
    key=("cik", "start_date"),
    # Looked at once a day, after SEC's issuers are refreshed.
    coverage=Coverage("day", by="write", lag=timedelta(days=1)),
    ready_at=time(6, 30),
    rules=(
        Rule("cik_is_ten_digits", "length(cik) = 10"),
        Rule("interval_ordered", "end_date IS NULL OR end_date >= start_date"),
        Rule(
            "start_basis_declared",
            "start_basis IN (" + ", ".join(f"'{basis}'" for basis in START_BASES) + ")",
        ),
    ),
)
