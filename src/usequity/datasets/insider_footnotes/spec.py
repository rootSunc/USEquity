from __future__ import annotations

from equitylake_core.spec import DatasetSpec, Lookup, Rule

SPEC = DatasetSpec(
    name="insider_footnotes",
    description=(
        "The footnote texts of each Form 3, 4 and 5 in `insider_transactions`: one row per "
        "footnote of a filing (`footnote_id` F1, F2, ...). A footnote explains a field of a "
        "line (a weighted-average price, a vesting schedule); which field cites it is on the "
        "filing, not stored here. Quarters from 2006 come from SEC's data sets (`package`); "
        "filings read from their own XML keep the text as filed. Known as of the filing's "
        "`accepted_at` in `filings`."
    ),
    columns={
        "cik": "VARCHAR",
        "accession": "VARCHAR",
        "footnote_id": "VARCHAR",
        "text": "VARCHAR",
        "form": "VARCHAR",
        "filed": "DATE",
        "package": "VARCHAR",
        "source": "VARCHAR",
    },
    key=("cik", "accession", "footnote_id"),
    time="filed",
    partition="year",
    sort=("cik", "filed", "accession", "footnote_id"),
    rules=(
        Rule("cik_is_ten_digits", "length(cik) = 10"),
        Rule("footnote_id_present", "length(footnote_id) > 0"),
    ),
    available=Lookup("filings", ("cik", "accession"), "accepted_at"),
)
