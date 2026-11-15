from __future__ import annotations

from equitylake_core.spec import DatasetSpec, Rule

SPEC = DatasetSpec(
    name="daily_bars",
    description=(
        "Unadjusted regular-session daily bars from the consolidated tape, one row per "
        "symbol per session. `symbol` is the ticker the security traded under that day: "
        "group by security through `symbol_history`, not by `symbol`. Preferred shares, "
        "warrants, rights and units are not covered."
    ),
    columns={
        "date": "DATE",
        "symbol": "VARCHAR",
        "open": "DOUBLE",
        "high": "DOUBLE",
        "low": "DOUBLE",
        "close": "DOUBLE",
        # Shares; a source that counts fractional shares gives a fractional volume.
        "volume": "DOUBLE",
        "vwap": "DOUBLE",
        "trades": "BIGINT",
        "source": "VARCHAR",
        # What is known to be off about the row; empty when nothing is.
        "flags": "VARCHAR[]",
    },
    key=("date", "symbol"),
    time="date",
    partition="month",
    sort=("symbol", "date"),
    rules=(
        Rule("high_is_highest", "high >= low AND high >= open AND high >= close"),
        Rule("low_is_lowest", "low <= open AND low <= close"),
        Rule("prices_positive", "open > 0 AND high > 0 AND low > 0 AND close > 0"),
        Rule("volume_not_negative", "volume >= 0"),
    ),
)
