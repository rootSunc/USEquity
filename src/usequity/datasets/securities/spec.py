from __future__ import annotations

from equitylake_core.coverage import Coverage
from equitylake_core.spec import DatasetSpec, Rule

#: Rebuilt as a whole once a week.
WEEKLY = Coverage("week", by="write")

SECURITIES = DatasetSpec(
    name="securities",
    description=(
        "One row per security the lake knows of, listed or delisted, with the attributes "
        "of its latest ticker. `security_id` is the lake's own and stays with the security "
        "through ticker changes."
    ),
    columns={
        "security_id": "VARCHAR",
        # The ticker it trades under now, or last traded under.
        "symbol": "VARCHAR",
        "name": "VARCHAR",
        # The reference source's type code: CS, ADRC, ETF, FUND, PFD, WARRANT, ...
        "type": "VARCHAR",
        "exchange": "VARCHAR",
        "cik": "VARCHAR",
        "figi": "VARCHAR",
        "share_class_figi": "VARCHAR",
        "active": "BOOLEAN",
        "delisted": "DATE",
        "source": "VARCHAR",
    },
    key=("security_id",),
    coverage=WEEKLY,
)

HISTORY = DatasetSpec(
    name="symbol_history",
    description=(
        "Which security a ticker meant, and from when to when (both days included; an "
        "open `end_date` is still running). A ticker on a day outside every interval is "
        "not identified. `start_date` 1970-01-01 means: since before anything says otherwise."
    ),
    columns={
        "symbol": "VARCHAR",
        "start_date": "DATE",
        "end_date": "DATE",
        "security_id": "VARCHAR",
        # What ties the interval to its security: directory, name_change or figi.
        "basis": "VARCHAR",
    },
    key=("symbol", "start_date"),
    coverage=WEEKLY,
    rules=(Rule("ends_after_it_starts", "end_date >= start_date"),),
)
