from __future__ import annotations

from equitylake_core.spec import DatasetSpec, Rule

SPEC = DatasetSpec(
    name="security_cusips",
    description=(
        "The security each CUSIP names, for joining tables that identify securities by "
        "CUSIP (`institutional_holdings`, `fails_to_deliver`) to the lake's. Derived from "
        "`fails_to_deliver`, which gives a CUSIP with the ticker it traded under that day: "
        "each day from 2016-01-04, where the lake's ticker history is whole, is resolved to "
        "the security that held the ticker, and a CUSIP is tied to the security at least "
        "nine in ten of its resolved days name (`agreement`). A security can have several "
        "CUSIPs over time; a CUSIP retired before 2016, or never failed to deliver, has no "
        "row."
    ),
    columns={
        "cusip": "VARCHAR",
        "security_id": "VARCHAR",
        # The ticker the CUSIP last appeared under, as fails_to_deliver spells it.
        "symbol": "VARCHAR",
        "first_seen": "DATE",
        "last_seen": "DATE",
        # Resolved days naming this security, and their share of all resolved days.
        "days": "INTEGER",
        "agreement": "DOUBLE",
    },
    key=("cusip",),
    rules=(
        Rule("cusip_is_nine_characters", "length(cusip) = 9"),
        Rule("agreement_decides", "agreement >= 0.9 AND agreement <= 1"),
        Rule("seen_in_order", "first_seen <= last_seen"),
    ),
)
