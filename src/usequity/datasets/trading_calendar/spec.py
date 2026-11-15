from __future__ import annotations

from equitylake_core.spec import DatasetSpec, Rule

SPEC = DatasetSpec(
    name="trading_calendar",
    description=(
        "Regular sessions of the US listed-equity market since 2016, through the end of "
        "next year. A day without a row is not a trading day."
    ),
    columns={
        "date": "DATE",
        "open_at": "TIMESTAMPTZ",
        "close_at": "TIMESTAMPTZ",
        # True on a 13:00 Eastern close.
        "early_close": "BOOLEAN",
    },
    key=("date",),
    time="date",
    rules=(Rule("closes_after_it_opens", "close_at > open_at"),),
)
