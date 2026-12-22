from __future__ import annotations

from datetime import date, time

from equitylake_core.coverage import Coverage
from equitylake_core.spec import DatasetSpec, Rule

from usequity.datasets import flags

#: The second source's open, high, low or close is not the stored one.
DIVERGENCE = "cross_source_divergence"
#: Restored through an odd-ratio event a watchlist source may not have applied yet.
GUESSED = "spin_off_guessed"
FLAGS = {
    DIVERGENCE: "the second source's open, high, low or close is not the stored one",
    GUESSED: (
        "restored from a watchlist source's adjusted prices through a recent odd-ratio "
        "event it may not have applied yet"
    ),
}

SPEC = DatasetSpec(
    name="daily_bars",
    description=(
        "Unadjusted regular-session daily bars from the consolidated tape, one row per "
        "symbol per session. `symbol` is the ticker the security traded under that day: "
        "group by security through `security_attributes`, not by `symbol`. `close` is the "
        "listing venue's official close where `official_closes` has one, else the last "
        "sale; `close_basis` says which, and `last` is always the last sale. `open`, "
        "`high` and `low` are the vendor's, so an official close can fall outside them. "
        "Identity can be unresolved. Interval types may include preferred shares, warrants, "
        "rights and units. Filter on the effective ticker interval for a specific population."
    ),
    columns={
        "trade_date": "DATE",
        "symbol": "VARCHAR",
        "open": "DOUBLE",
        "high": "DOUBLE",
        "low": "DOUBLE",
        # The official close where known, else the last sale (``close_basis``).
        "close": "DOUBLE",
        # Shares; a source that counts fractional shares gives a fractional volume.
        "volume": "BIGINT",
        "vwap": "DOUBLE",
        "trades": "BIGINT",
        "source": "VARCHAR",
        # What is known to be off about the row; empty when nothing is.
        "flags": "VARCHAR[]",
        # The vendor's last sale: what ``close`` was before official closes.
        "last": "DOUBLE",
        # official_close, closing_auction or last_sale.
        "close_basis": "VARCHAR",
    },
    key=("trade_date", "symbol"),
    time="trade_date",
    partition="month",
    sort=("symbol", "trade_date"),
    prices=("open", "high", "low", "close", "last", "vwap"),
    # Owed for every session from the first one the source serves.
    coverage=Coverage("session", start=date(2016, 1, 4)),
    # Initial value: the daily sync already runs at 06:30 New York. The planner
    # does not wait on this clock yet, so evening catch-up is unchanged.
    ready_at=time(6, 30),
    rules=(
        Rule("high_is_highest", "high >= low AND high >= open AND high >= last"),
        Rule("low_is_lowest", "low <= open AND low <= last"),
        Rule("prices_positive", "open > 0 AND high > 0 AND low > 0 AND close > 0 AND last > 0"),
        Rule(
            "close_basis_known",
            "close_basis IN ('official_close', 'closing_auction', 'last_sale') "
            "AND (close_basis <> 'last_sale' OR close = last)",
        ),
        Rule("volume_not_negative", "volume >= 0"),
        flags.declared(FLAGS),
    ),
)
