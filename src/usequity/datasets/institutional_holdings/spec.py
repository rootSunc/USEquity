from __future__ import annotations

from datetime import date, time, timedelta

from equitylake_core.coverage import Coverage
from equitylake_core.spec import DatasetSpec, Rule

SPEC = DatasetSpec(
    name="institutional_holdings",
    description=(
        "Every line of the information table of every Form 13F-HR (and amendment) since "
        "2013-04: what an institutional investment manager (`cik`) held at the end of a "
        "quarter (`period`), one row per security, class, put or call, and discretion. "
        "Securities are named by `cusip` as filed (upper-cased); `security_cusips` gives the "
        "lake's security for most. `value` is in dollars. The form asked for thousands until 2023-01-03 and "
        "dollars after, but many filers used the other unit, so a filing whose values per share are a "
        "thousandfold off other managers' for the same securities that quarter is read in "
        "the other unit (`institutional_reports.value_unit`). `shares` is shares "
        "or, when `amount_type` is PRN, principal. An amendment either restates the whole "
        "report or adds holdings to it: see `institutional_reports`. From SEC's Form 13F data "
        "sets (`package`); known from the end of the day it was filed."
    ),
    columns={
        "cik": "VARCHAR",
        "accession": "VARCHAR",
        "line": "INTEGER",
        "form": "VARCHAR",
        "period": "DATE",
        "filed": "DATE",
        "issuer_name": "VARCHAR",
        "title_of_class": "VARCHAR",
        "cusip": "VARCHAR",
        # The FIGI a filer gave, optional since 2023; mostly blank.
        "figi": "VARCHAR",
        "value": "DOUBLE",
        "shares": "DOUBLE",
        "amount_type": "VARCHAR",
        "put_call": "VARCHAR",
        "discretion": "VARCHAR",
        # The numbers of the other managers sharing discretion, as listed on the report.
        "other_managers": "VARCHAR",
        "voting_sole": "DOUBLE",
        "voting_shared": "DOUBLE",
        "voting_none": "DOUBLE",
        "package": "VARCHAR",
        "source": "VARCHAR",
    },
    key=("cik", "accession", "line"),
    time="filed",
    partition="year",
    sort=("cik", "filed", "accession", "line"),
    rules=(
        Rule("cik_is_ten_digits", "length(cik) = 10"),
        Rule("line_from_one", "line >= 1"),
        Rule("amount_type_declared", "amount_type IS NULL OR amount_type IN ('SH', 'PRN')"),
        Rule("put_or_call", "put_call IS NULL OR put_call IN ('PUT', 'CALL')"),
    ),
    available="filed",
    coverage=Coverage("quarter", start=date(2013, 4, 1), lag=timedelta(days=50)),
    ready_at=time(6, 30),
)
