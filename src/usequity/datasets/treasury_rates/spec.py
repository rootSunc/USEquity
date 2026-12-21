from __future__ import annotations

from datetime import time, timedelta

from equitylake_core.coverage import Coverage
from equitylake_core.spec import DatasetSpec, Rule

SPEC = DatasetSpec(
    name="treasury_rates",
    description=(
        "The U.S. Treasury's daily par yield curve: one row per business day and tenor, "
        "from 1990. `rate` is the bond-equivalent yield in percent a year, as the Treasury "
        "publishes it, 1-month to 30-year: the 20-year from 1993-10, the 1-month from "
        "2001-07, the 2-month from 2018-10, the 4-month from 2022-10, the 1.5-month from "
        "2025-02, and no 30-year from 2002-02 to 2006-02, when it was not issued. Days "
        "follow the bond market's calendar, not the stock market's. For a daily risk-free "
        "rate take the 1-month or 3-month rate of the session's last published day."
    ),
    columns={
        # The day the curve describes.
        "rate_date": "DATE",
        # As published, shortened: 1M, 1.5M, 3M, 1Y, 30Y.
        "tenor": "VARCHAR",
        # The tenor in months, for sorting and interpolating.
        "months": "DOUBLE",
        # Percent a year.
        "rate": "DOUBLE",
        "source": "VARCHAR",
    },
    key=("rate_date", "tenor"),
    time="rate_date",
    sort=("tenor", "rate_date"),
    # Refreshed whole for the current year once a day has passed since the last.
    coverage=Coverage("day", by="write", lag=timedelta(days=1)),
    ready_at=time(6, 30),
    rules=(
        Rule("months_positive", "months > 0"),
        Rule("rate_plausible", "rate IS NULL OR rate BETWEEN -5 AND 25"),
    ),
)
