from __future__ import annotations

from equitylake_core.spec import DatasetSpec, Rule

EQUITY_TYPES: tuple[str, ...] = ("CS", "ADRC")

SPEC = DatasetSpec(
    name="valuation_metrics",
    schema_version=2,
    description=(
        "Daily point-in-time valuation metrics for regular-line common stocks and ADRs "
        "(`asset_type` in CS, ADRC), derived offline from `daily_bars`, `adj_factors`, "
        "`securities`, `security_attributes`, `shares_outstanding`, `fundamentals` and "
        "`filings`. Every filing is visible on a session only when its EDGAR acceptance "
        "timestamp is at or before 16:00 America/New_York on that session (after-hours "
        "filings take effect on the following session). Unknown acceptance times are "
        "excluded. `shares_pit` restates the latest "
        "non-stale (`<= 400` days) class share count to the session's share units using "
        "`adj_factors.share_factor` (excluding inferred splits). `market_cap` is class "
        "market value (`close * shares_pit`). For ADRs `shares_pit` counts depositary shares: "
        "the reported count over `shares_outstanding.shares_per_security`. Counts flagged "
        "`unit_error` or `ads_ratio_unknown` are skipped, so an ADR whose filings state no "
        "ratio has no `market_cap` or ratios. `issuer_market_cap` aggregates listed common "
        "classes plus any unlisted common class reported on the same cover page so "
        "`pe_ttm`, `pb` and `ps_ttm` remain consistent for multi-class issuers."
    ),
    columns={
        "trade_date": "DATE",
        "symbol": "VARCHAR",
        # Regular-session unadjusted close in USD.
        "close": "DOUBLE",
        # Point-in-time class share count restated to `trade_date` share units.
        "shares_pit": "DOUBLE",
        # Class market capitalization in USD (`close * shares_pit`).
        "market_cap": "DOUBLE",
        # Total issuer common equity capitalization in USD used as ratio numerator.
        "issuer_market_cap": "DOUBLE",
        # Point-in-time trailing-four-quarter (or latest annual) GAAP net income in USD.
        "net_income_ttm": "DOUBLE",
        # Point-in-time trailing-four-quarter (or latest annual) GAAP revenue in USD.
        "revenue_ttm": "DOUBLE",
        # Point-in-time latest GAAP stockholders' equity in USD.
        "equity_pit": "DOUBLE",
        # `issuer_market_cap / net_income_ttm` (null when net income is zero or missing).
        "pe_ttm": "DOUBLE",
        # `issuer_market_cap / equity_pit` (null when equity is zero or missing).
        "pb": "DOUBLE",
        # `issuer_market_cap / revenue_ttm` (null when revenue is non-positive or missing).
        "ps_ttm": "DOUBLE",
        # Filing date of the share count used.
        "shares_filed": "DATE",
        # Latest filing date among the fundamental inputs visible on `trade_date`.
        "fundamentals_filed": "DATE",
    },
    key=("trade_date", "symbol"),
    time="trade_date",
    partition="month",
    sort=("symbol", "trade_date"),
    rules=(
        Rule("close_positive", "close > 0"),
        Rule("shares_pit_positive", "shares_pit IS NULL OR shares_pit > 0"),
        Rule("market_cap_positive", "market_cap IS NULL OR market_cap > 0"),
        Rule("issuer_market_cap_positive", "issuer_market_cap IS NULL OR issuer_market_cap > 0"),
        Rule("ps_ttm_positive", "ps_ttm IS NULL OR ps_ttm > 0"),
    ),
)
