from __future__ import annotations

from equitylake_core.spec import DatasetSpec, Lookup, Rule

SPEC = DatasetSpec(
    name="fundamentals",
    schema_version=2,
    description=(
        "A small set of standard items (revenue, net income, assets, ...) per issuer and "
        "period, from selected US GAAP and IFRS (ifrs-full) facts, once per filing. Each item is taken "
        "from the first of its listed concepts a filing used, so one filing never mixes two "
        "definitions. A filing that states no net income but profit including minority interests "
        "has that profit less the minority's share as `net_income`, if it settles the share. "
        "A quarter a filing only reported cumulatively (Q4 in a 10-K, Q2 and Q3 "
        "of a cash flow statement) is the difference of two cumulative periods with the same "
        "start, the earlier one as known at the later filing’s EDGAR acceptance; such rows have `derived`. "
        "Per-share and share-count items are never differenced. Only mapped concepts in "
        "the expected units are included. Monetary values must be reported in USD."
    ),
    columns={
        "cik": "VARCHAR",
        "item": "VARCHAR",
        # Null for a balance at a moment.
        "period_start": "DATE",
        "period_end": "DATE",
        # 0 for a moment; about 91 for a quarter, 365 for a year.
        "days": "INTEGER",
        # instant, quarter or year.
        "period_type": "VARCHAR",
        # YYYY-MM the period ends in (its end less 15 days): with period_type, what
        # identifies a period across filings that give its ends a day apart.
        "period": "VARCHAR",
        "value": "DOUBLE",
        "unit": "VARCHAR",
        # The concept the value came from (for a derived quarter, the cumulative one's).
        "concept": "VARCHAR",
        "accession": "VARCHAR",
        "filed": "DATE",
        "form": "VARCHAR",
        "fiscal_year": "INTEGER",
        "fiscal_period": "VARCHAR",
        "derived": "BOOLEAN",
    },
    key=("cik", "item", "period", "period_type", "accession"),
    time="period_end",
    partition="year",
    sort=("cik", "item", "period_end", "filed"),
    order=("cik", "item", "period_end", "period_type", "filed", "accession"),
    # Known when its filing was accepted. A read keeps one row per issuer, item and
    # period: the latest filing's, of those known by its moment.
    available=Lookup("filings", ("cik", "accession"), "accepted_at"),
    fact=("cik", "item", "period", "period_type"),
    rules=(
        Rule("days_not_negative", "days >= 0"),
        Rule("known_period_type", "period_type IN ('instant', 'quarter', 'year')"),
    ),
)
