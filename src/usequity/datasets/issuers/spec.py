from __future__ import annotations

from equitylake_core.spec import DatasetSpec, Rule

SPEC = DatasetSpec(
    name="issuers",
    description=(
        "One row per SEC registrant the lake follows: every CIK a known security points to, "
        "and every company on SEC's list of listed tickers. Attributes are SEC's as of the "
        "latest fetch, not as they were."
    ),
    columns={
        # Ten digits, zero-padded, as `securities.cik`.
        "cik": "VARCHAR",
        "name": "VARCHAR",
        # operating, other, ...
        "entity_type": "VARCHAR",
        "sic": "VARCHAR",
        "sic_description": "VARCHAR",
        # Large accelerated filer, Non-accelerated filer, ...
        "category": "VARCHAR",
        # MMDD of the fiscal year's last day.
        "fiscal_year_end": "VARCHAR",
        "state_of_incorporation": "VARCHAR",
        "ein": "VARCHAR",
        "tickers": "VARCHAR[]",
        "exchanges": "VARCHAR[]",
        "source": "VARCHAR",
    },
    key=("cik",),
    rules=(Rule("cik_is_ten_digits", "length(cik) = 10"),),
)
