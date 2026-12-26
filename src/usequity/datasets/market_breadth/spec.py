from __future__ import annotations

from equitylake_core.spec import DatasetSpec, Rule

EQUITY_TYPES: tuple[str, ...] = ("CS", "ADRC")

SPEC = DatasetSpec(
    name="market_breadth",
    description=(
        "Daily US equity market-breadth indicators derived offline from `daily_bars`, "
        "`returns`, `securities` and `security_attributes` over regular-line common "
        "stocks and ADRs (`asset_type` in CS, ADRC). Moving-average and 52-week "
        "high/low shares track each security continuously across ticker changes using "
        "total-return-adjusted price levels compounded from `returns.ret` so splits "
        "and dividends do not distort long-window indicators. Advance and decline "
        "counts measure sessions with strictly positive or strictly negative total "
        "returns; flat sessions are excluded from `advance_ratio`."
    ),
    columns={
        "trade_date": "DATE",
        # Eligible common stocks and ADRs with a positive regular-session close.
        "total_count": "INTEGER",
        "advance_count": "INTEGER",
        "decline_count": "INTEGER",
        # advance_count / (advance_count + decline_count), null when no movers.
        "advance_ratio": "DOUBLE",
        "above_sma50_count": "INTEGER",
        "above_sma50_total": "INTEGER",
        "above_sma50_share": "DOUBLE",
        "above_sma200_count": "INTEGER",
        "above_sma200_total": "INTEGER",
        "above_sma200_share": "DOUBLE",
        "new_high_52w_count": "INTEGER",
        "new_low_52w_count": "INTEGER",
        "new_52w_total": "INTEGER",
        "new_high_52w_share": "DOUBLE",
        "new_low_52w_share": "DOUBLE",
    },
    key=("trade_date",),
    time="trade_date",
    sort=("trade_date",),
    rules=(
        Rule("total_count_nonneg", "total_count >= 0"),
        Rule("advance_count_nonneg", "advance_count >= 0 AND decline_count >= 0"),
        Rule("advance_ratio_unit", "advance_ratio IS NULL OR advance_ratio BETWEEN 0 AND 1"),
        Rule(
            "above_sma50_share_unit",
            "above_sma50_share IS NULL OR above_sma50_share BETWEEN 0 AND 1",
        ),
        Rule(
            "above_sma200_share_unit",
            "above_sma200_share IS NULL OR above_sma200_share BETWEEN 0 AND 1",
        ),
        Rule(
            "new_high_52w_share_unit",
            "new_high_52w_share IS NULL OR new_high_52w_share BETWEEN 0 AND 1",
        ),
        Rule(
            "new_low_52w_share_unit",
            "new_low_52w_share IS NULL OR new_low_52w_share BETWEEN 0 AND 1",
        ),
    ),
)
