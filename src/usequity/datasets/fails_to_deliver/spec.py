from __future__ import annotations

from datetime import date, time, timedelta

from equitylake_core.coverage import Coverage
from equitylake_core.spec import DatasetSpec, Rule

SPEC = DatasetSpec(
    name="fails_to_deliver",
    description=(
        "SEC's fails-to-deliver data: for each settlement day since 2009-07, every security "
        "with a balance of shares that failed to be delivered at NSCC, by `cusip`, with the "
        "ticker (`symbol`, without punctuation: BRKB) and description the file gives, the "
        "failed quantity and the prior day's closing price. A day lists only securities "
        "with fails, and only aggregate balances of 10,000 shares or more before 2009-07 "
        "(not held here). SEC posts each half month about two weeks after it ends, and "
        "once a month later; `published` errs late (a month after the half month ends), "
        "and rows are known from the end of that day."
    ),
    columns={
        "settlement_date": "DATE",
        "cusip": "VARCHAR",
        "symbol": "VARCHAR",
        "quantity": "BIGINT",
        "price": "DOUBLE",
        "description": "VARCHAR",
        "published": "DATE",
        "package": "VARCHAR",
        "source": "VARCHAR",
    },
    key=("settlement_date", "cusip"),
    time="settlement_date",
    partition="year",
    sort=("settlement_date", "cusip"),
    rules=(
        Rule("cusip_is_nine_characters", "length(cusip) = 9"),
        Rule("quantity_positive", "quantity IS NULL OR quantity > 0"),
        Rule("published_after_settlement", "published > settlement_date"),
    ),
    available="published",
    # Settlement holidays (Columbus Day, Veterans Day) are equity sessions with no FTD file.
    coverage=Coverage("month", start=date(2016, 1, 1), lag=timedelta(days=31)),
    ready_at=time(6, 30),
)
