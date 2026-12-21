from __future__ import annotations

from datetime import date, time

from equitylake_core.coverage import Coverage
from equitylake_core.spec import DatasetSpec, Rule

SPEC = DatasetSpec(
    name="short_volume",
    description=(
        "FINRA's daily short sale volume: for each session from 2016-01-04 and ticker, the "
        "shares sold short, sold short exempt, and all shares traded, as reported to "
        "FINRA's trade reporting facilities. That is off-exchange trading only (dark pools, "
        "wholesalers, internalized orders), not exchange volume, so `total_volume` is a part "
        "of the day's volume and `short_volume / total_volume` a ratio of that part. From "
        "FINRA's consolidated file since 2018-08-01, before then the sum of the facilities' "
        "files (`origin`), which agree. `markets` names the facilities (Q Nasdaq Carteret, "
        "B Nasdaq Chicago, N NYSE, D the ADF). Posted the evening of the session."
    ),
    columns={
        "trade_date": "DATE",
        "symbol": "VARCHAR",
        "short_volume": "DOUBLE",
        "short_exempt_volume": "DOUBLE",
        "total_volume": "DOUBLE",
        "markets": "VARCHAR",
        # consolidated or facilities.
        "origin": "VARCHAR",
        "source": "VARCHAR",
    },
    key=("symbol", "trade_date"),
    time="trade_date",
    partition="year",
    sort=("trade_date", "symbol"),
    rules=(
        Rule("origin_declared", "origin IN ('consolidated', 'facilities')"),
        Rule("short_within_total", "short_volume <= total_volume + 1"),
        Rule("volumes_not_negative", "short_volume >= 0 AND total_volume >= 0"),
    ),
    available="trade_date",
    coverage=Coverage("session", start=date(2016, 1, 4)),
    ready_at=time(6, 30),
)
