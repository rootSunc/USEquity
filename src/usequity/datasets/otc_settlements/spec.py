"""Terminal outcomes reviewed against the original class and all intervening actions."""

from equitylake_core.spec import DatasetSpec, Rule

SPEC = DatasetSpec(
    name="otc_settlements",
    schema_version=2,
    description=(
        "Reviewed terminal outcomes after an exchange exit. One per security and final "
        "exchange bar. The final OTC ticker may differ from both earlier tickers. "
        "Proceeds are USD per original share. For property_estimate this is the issuer fair "
        "value of a mandatory noncash package at emergence before account rounding. "
        "Otherwise it is cash including prior distributions. A "
        "stock merger adds new_shares of recipient_id per original share. "
        "An OTC move can precede a frozen last exchange bar. "
        "The dates identify the market move and final notice, not when cash was usable. "
        "The notice ID refers to the FINRA Daily List. Additional evidence may include "
        "an SEC accession or UPC notice. This is a retrospective, incomplete sample. "
        "Unsettled rights, indicative amounts and hypothetical sales are excluded."
    ),
    columns={
        "security_id": "VARCHAR",
        "last_trade": "DATE",
        "symbol": "VARCHAR",
        "first_otc": "DATE",
        "first_symbol": "VARCHAR",
        "otc_symbol": "VARCHAR",
        "notice_date": "DATE",
        "notice_id": "VARCHAR",
        "evidence": "VARCHAR",
        "outcome": "VARCHAR",
        "proceeds": "DOUBLE",
        "new_shares": "DOUBLE",
        "new_symbol": "VARCHAR",
        "recipient_id": "VARCHAR",
        "published": "DATE",
        "source": "VARCHAR",
    },
    key=("security_id", "last_trade"),
    time="last_trade",
    partition="year",
    sort=("last_trade", "security_id"),
    available="published",
    rules=(
        Rule(
            "otc_dates",
            "(first_otc IS NOT NULL AND notice_date >= greatest(first_otc, last_trade) "
            "AND (notice_date > last_trade OR (outcome = 'property_estimate' AND first_otc < last_trade)) "
            "AND published >= notice_date) IS TRUE",
        ),
        Rule(
            "otc_evidence",
            "(source = 'finra' AND length(trim(symbol)) > 0 AND length(trim(first_symbol)) > 0 "
            "AND length(trim(otc_symbol)) > 0 AND length(trim(notice_id)) > 0 "
            "AND length(trim(evidence)) > 0) IS TRUE",
        ),
        Rule(
            "otc_proceeds",
            "(isfinite(proceeds) AND ((outcome IN ('cash_merger', 'liquidation', 'property_estimate') AND proceeds > 0) "
            "OR (outcome = 'no_recovery' AND proceeds = 0) "
            "OR (outcome = 'stock_merger' AND proceeds >= 0))) IS TRUE",
        ),
        Rule(
            "otc_property",
            "outcome != 'property_estimate' OR "
            "regexp_matches(evidence, ' [|] Property estimate [0-9a-f]{64}$') IS TRUE",
        ),
        Rule(
            "otc_recipient",
            "CASE WHEN outcome = 'stock_merger' THEN (new_shares > 0 AND isfinite(new_shares) "
            "AND length(trim(new_symbol)) > 0 AND length(trim(recipient_id)) > 0 "
            "AND recipient_id != security_id) IS TRUE "
            "ELSE new_shares IS NULL AND new_symbol IS NULL AND recipient_id IS NULL END",
        ),
    ),
)
