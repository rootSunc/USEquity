from __future__ import annotations

from datetime import date, time, timedelta

from equitylake_core.coverage import Coverage
from equitylake_core.spec import DatasetSpec, Rule

SPEC = DatasetSpec(
    name="short_interest",
    description=(
        "Short interest twice a month from 2017-12-29: the shares held short at the end of "
        "each settlement date (mid-month and month end), by ticker, for exchange-listed and "
        "OTC securities alike, as brokers report them to FINRA. With the previous figure, "
        "the average daily volume over the period and the days to cover FINRA gives. "
        "`published` errs late: the tenth session after the settlement date, where FINRA "
        "posts on about the seventh; rows are known from the end of that day."
    ),
    columns={
        "settlement_date": "DATE",
        "symbol": "VARCHAR",
        "issue_name": "VARCHAR",
        # FINRA's market class: NYSE, NNM (Nasdaq), ARCA, BATS, OTC, ...
        "market": "VARCHAR",
        "short_interest": "DOUBLE",
        "previous_short_interest": "DOUBLE",
        "average_daily_volume": "DOUBLE",
        "days_to_cover": "DOUBLE",
        "split": "BOOLEAN",
        "revised": "BOOLEAN",
        "published": "DATE",
        "source": "VARCHAR",
    },
    key=("symbol", "settlement_date"),
    time="settlement_date",
    partition="year",
    sort=("settlement_date", "symbol"),
    rules=(
        Rule("short_interest_not_negative", "short_interest IS NULL OR short_interest >= 0"),
        Rule("published_after_settlement", "published > settlement_date"),
    ),
    available="published",
    # Twice a month: a month is covered when a settlement in it has rows.
    coverage=Coverage("month", start=date(2017, 12, 1), lag=timedelta(days=20)),
    ready_at=time(6, 30),
)
