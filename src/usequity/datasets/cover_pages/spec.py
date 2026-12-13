from __future__ import annotations

from equitylake_core.spec import DatasetSpec, Rule

SPEC = DatasetSpec(
    name="cover_pages",
    description=(
        "The cover page of every filing that states its common shares outstanding "
        "(`dei:EntityCommonStockSharesOutstanding`), from SEC's Financial Statement and Notes "
        "data sets: one row per filing and share class. `share_class` is the XBRL dimension "
        "the count was tagged with (`ClassOfStock=CommonClassA`), empty for a count without "
        "one. `symbols` and `titles` are the trading symbols and Section 12(b) titles the "
        "cover tags under the same class; a class with symbols but no count (a preferred "
        "stock, a note, a common stock counted without a class) has a row with no count. "
        "Filings from 2019 on tag symbols; earlier ones only counts. `package` names "
        "the data set the row came from."
    ),
    columns={
        "cik": "VARCHAR",
        "accession": "VARCHAR",
        "form": "VARCHAR",
        "filed": "DATE",
        "accepted_at": "TIMESTAMPTZ",
        "share_class": "VARCHAR",
        # The date the count is as of; null on the empty class when only symbols are tagged.
        "as_of_date": "DATE",
        "shares": "DOUBLE",
        "symbols": "VARCHAR[]",
        "titles": "VARCHAR[]",
        "package": "VARCHAR",
        "source": "VARCHAR",
    },
    key=("accession", "share_class"),
    time="filed",
    partition="year",
    sort=("cik", "filed", "accession", "share_class"),
    rules=(
        Rule("cik_is_ten_digits", "length(cik) = 10"),
        Rule("count_has_a_date", "(shares IS NULL) = (as_of_date IS NULL)"),
        Rule("shares_not_negative", "shares IS NULL OR shares >= 0"),
    ),
    available="accepted_at",
)
