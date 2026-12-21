from __future__ import annotations

from datetime import date, time, timedelta

from equitylake_core.coverage import Coverage
from equitylake_core.spec import DatasetSpec, Lookup, Rule

SPEC = DatasetSpec(
    name="insider_owners",
    description=(
        "Who filed each Form 3, 4 and 5 in `insider_transactions`: one row per reporting "
        "owner of a filing (a filing made jointly has several), with how the owner is related "
        "to the issuer (`director`, `officer` and its `officer_title`, `ten_percent_owner`, "
        "`other` and its `other_text`). Known as of the filing's `accepted_at` in `filings`."
    ),
    columns={
        "cik": "VARCHAR",
        "accession": "VARCHAR",
        "owner_cik": "VARCHAR",
        "owner_name": "VARCHAR",
        "director": "BOOLEAN",
        "officer": "BOOLEAN",
        "ten_percent_owner": "BOOLEAN",
        "other": "BOOLEAN",
        "officer_title": "VARCHAR",
        "other_text": "VARCHAR",
        "form": "VARCHAR",
        "filed": "DATE",
        "package": "VARCHAR",
        "source": "VARCHAR",
    },
    key=("cik", "accession", "owner_cik"),
    time="filed",
    partition="year",
    sort=("cik", "filed", "accession", "owner_cik"),
    rules=(
        Rule("cik_is_ten_digits", "length(cik) = 10"),
        Rule("owner_cik_is_ten_digits", "length(owner_cik) = 10"),
    ),
    available=Lookup("filings", ("cik", "accession"), "accepted_at"),
    coverage=Coverage("quarter", start=date(2006, 1, 1), lag=timedelta(days=14)),
    ready_at=time(6, 30),
)
