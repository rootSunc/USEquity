from __future__ import annotations

from datetime import date, time

from equitylake_core.coverage import Coverage
from equitylake_core.spec import DatasetSpec, Rule

SPEC = DatasetSpec(
    name="official_closes",
    description=(
        "The official close of each security that had one, from the consolidated tape: the "
        "listing exchange's own official-close print (condition M, in the data from "
        "2021-06-10), else its closing auction's cross (condition 6). This is the price "
        "exchanges, indices and most data vendors call the close, and `daily_bars.close` "
        "where there is one. It differs from the last sale (`daily_bars.last`) on some 5% "
        "of rows: thinly traded names whose cross was an odd lot, and, before mid-2022, "
        "liquid funds whose last sale was a print from after the auction. A security with "
        "neither print has no row."
    ),
    columns={
        "trade_date": "DATE",
        "symbol": "VARCHAR",
        "price": "DOUBLE",
        # official_close (an M print of the listing venue) or closing_auction (the cross).
        "basis": "VARCHAR",
        # The venue code of the print (N NYSE, P NYSE Arca, Q or T Nasdaq, A NYSE American, Z Cboe BZX).
        "venue": "VARCHAR",
        # Shares crossed in the auction; null for an official-close print.
        "size": "DOUBLE",
        "at": "TIMESTAMPTZ",
        "source": "VARCHAR",
    },
    key=("trade_date", "symbol"),
    time="trade_date",
    partition="month",
    sort=("symbol", "trade_date"),
    coverage=Coverage("session", start=date(2016, 1, 4)),
    ready_at=time(6, 30),
    rules=(
        Rule("price_positive", "price > 0"),
        Rule("known_basis", "basis IN ('official_close', 'closing_auction')"),
    ),
)
