from __future__ import annotations

from datetime import date, time, timedelta

from equitylake_core.coverage import Coverage
from equitylake_core.spec import DatasetSpec, Rule

SPEC = DatasetSpec(
    name="institutional_reports",
    description=(
        "Every Form 13F (13F-HR, 13F-NT and amendments) since 2013-04, one row per filing: "
        "the manager, the quarter reported (`period`), the report type (holdings, notice "
        "that another manager reports them, or a combination), and the totals of its "
        "information table. An amendment is a `restatement` of the whole report or adds "
        "`new_holdings` to it. `value_unit` is the unit the filing reported "
        "values in and `value_unit_basis` how it was decided; `value_total` is in dollars "
        "like `institutional_holdings.value`. Known from the end of the day it was filed."
    ),
    columns={
        "cik": "VARCHAR",
        "accession": "VARCHAR",
        "form": "VARCHAR",
        "period": "DATE",
        "filed": "DATE",
        "manager_name": "VARCHAR",
        # holdings, notice or combination.
        "report_type": "VARCHAR",
        "amendment_number": "INTEGER",
        # restatement or new_holdings; null when not an amendment.
        "amendment_type": "VARCHAR",
        "file_number": "VARCHAR",
        "other_managers_count": "INTEGER",
        "entry_total": "BIGINT",
        "value_total": "DOUBLE",
        "confidential_omitted": "BOOLEAN",
        # thousands or dollars: the unit the filing's values were reported in.
        "value_unit": "VARCHAR",
        # form: the unit the form asked for on the filing date; peers: the filing's values
        # per share were a thousandfold off other managers' for the same securities.
        "value_unit_basis": "VARCHAR",
        "package": "VARCHAR",
        "source": "VARCHAR",
    },
    key=("cik", "accession"),
    time="filed",
    partition="year",
    sort=("cik", "filed", "accession"),
    rules=(
        Rule("cik_is_ten_digits", "length(cik) = 10"),
        Rule(
            "report_type_declared",
            "report_type IS NULL OR report_type IN ('holdings', 'notice', 'combination')",
        ),
        Rule("value_unit_declared", "value_unit IN ('thousands', 'dollars')"),
        Rule("value_unit_basis_declared", "value_unit_basis IN ('form', 'peers')"),
        Rule(
            "amendment_type_declared",
            "amendment_type IS NULL OR amendment_type IN ('restatement', 'new_holdings')",
        ),
    ),
    available="filed",
    coverage=Coverage("quarter", start=date(2013, 4, 1), lag=timedelta(days=50)),
    ready_at=time(6, 30),
)
