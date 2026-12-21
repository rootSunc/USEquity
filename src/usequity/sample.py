"""A small lake the examples can run on, with a survivor, a laggard and a delisting.

The rows are invented. They are enough for a momentum rank that still holds a
name after it leaves, an earnings reaction, and a delisting return that changes
the portfolio. A real lake is read the same way: ``open_lake().load(...)``.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from pathlib import Path

import polars as pl

from usequity import REGISTRY, USLake

__all__ = ["SESSIONS", "build"]

#: January 2024 sessions, without the 15th (Martin Luther King Jr. Day).
SESSIONS = tuple(
    date(2024, 1, day) for day in range(2, 32) if date(2024, 1, day).weekday() < 5 and day != 15
)

WIN, LOSE, DEAD = "WIN", "LOSE", "DEAD"
WIN_ID, LOSE_ID, DEAD_ID = "S_WIN", "S_LOSE", "S_DEAD"
DEAD_LAST = date(2024, 1, 12)


def build(root: str | Path) -> USLake:
    """Make the sample lake at *root* and return it."""
    lake = USLake.init(root, REGISTRY)
    sessions = list(SESSIONS)
    with lake.write("sample") as write:
        write.put("trading_calendar", _calendar(sessions))
        write.put("securities", _securities())
        write.put("security_attributes", _attributes())
        write.put("daily_bars", _bars(sessions))
        write.put("returns", _returns(sessions))
        write.put("earnings_announcements", _earnings())
        write.commit()
    return lake


def _calendar(sessions: list[date]) -> pl.DataFrame:
    opens = [datetime.combine(day, time(14, 30), tzinfo=UTC) for day in sessions]
    closes = [datetime.combine(day, time(21, 0), tzinfo=UTC) for day in sessions]
    return pl.DataFrame(
        {
            "trade_date": sessions,
            "open_at": opens,
            "close_at": closes,
            "early_close": [False] * len(sessions),
        }
    )


def _securities() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "security_id": [WIN_ID, LOSE_ID, DEAD_ID],
            "symbol": [WIN, LOSE, DEAD],
            "name": ["Winner Inc", "Laggard Inc", "Gone Inc"],
            "asset_type": ["CS", "CS", "CS"],
            "type_basis": ["vendor", "vendor", "vendor"],
            "exchange": ["NYSE", "NYSE", "NYSE"],
            "cik": ["0000000001", "0000000002", "0000000003"],
            "figi": [None, None, None],
            "share_class_figi": [None, None, None],
            "figi_source": [None, None, None],
            "active": [True, True, False],
            "delist_date": [None, None, DEAD_LAST],
            "source": ["sample", "sample", "sample"],
            "cik_check": ["ok", "ok", "ok"],
            "vendor_cik": [None, None, None],
        }
    )


def _attributes() -> pl.DataFrame:
    start = SESSIONS[0]
    return pl.DataFrame(
        {
            "symbol": [WIN, LOSE, DEAD],
            "start_date": [start, start, start],
            "end_date": [None, None, DEAD_LAST],
            "security_id": [WIN_ID, LOSE_ID, DEAD_ID],
            "name": ["Winner Inc", "Laggard Inc", "Gone Inc"],
            "asset_type": ["CS", "CS", "CS"],
            "exchange": ["NYSE", "NYSE", "NYSE"],
            "basis": ["directory", "directory", "directory"],
            "start_basis": ["stated", "stated", "stated"],
            "status": ["listed", "listed", "delisted"],
            "line": ["regular", "regular", "regular"],
        }
    )


def _path(symbol: str, sessions: list[date]) -> list[tuple[date, float]]:
    price = {WIN: 10.0, LOSE: 10.0, DEAD: 10.0}[symbol]
    step = {WIN: 1.02, LOSE: 0.99, DEAD: 1.01}[symbol]
    rows = []
    for day in sessions:
        if symbol == DEAD and day > DEAD_LAST:
            break
        rows.append((day, round(price, 4)))
        price *= step
    return rows


def _bars(sessions: list[date]) -> pl.DataFrame:
    rows = []
    for symbol in (WIN, LOSE, DEAD):
        for day, close in _path(symbol, sessions):
            rows.append(
                {
                    "trade_date": day,
                    "symbol": symbol,
                    "open": close,
                    "high": close,
                    "low": close,
                    "close": close,
                    "volume": 1_000,
                    "vwap": close,
                    "trades": 10,
                    "source": "sample",
                    "flags": [],
                    "last": close,
                    "close_basis": "last_sale",
                }
            )
    return pl.DataFrame(rows, schema_overrides={"flags": pl.List(pl.String), "volume": pl.Int64})


def _returns(sessions: list[date]) -> pl.DataFrame:
    rows = []
    for symbol in (WIN, LOSE, DEAD):
        path = _path(symbol, sessions)
        previous = None
        for day, close in path:
            ret = None if previous is None else close / previous[1] - 1
            delist = -0.5 if symbol == DEAD and day == DEAD_LAST else None
            rows.append(
                {
                    "trade_date": day,
                    "symbol": symbol,
                    "prev_date": None if previous is None else previous[0],
                    "ret": ret,
                    "retx": ret,
                    "delisting_return": delist,
                    "delisting_basis": "cash_merger" if delist is not None else None,
                    "flags": [],
                }
            )
            previous = (day, close)
    return pl.DataFrame(rows, schema_overrides={"flags": pl.List(pl.String)})


def _earnings() -> pl.DataFrame:
    announced = datetime(2024, 1, 17, 21, 5, tzinfo=UTC)
    return pl.DataFrame(
        {
            "cik": ["0000000001"],
            "accession": ["0000000001-24-000001"],
            "announced_at": [announced],
            "filed": [date(2024, 1, 17)],
            "event_date": [date(2024, 1, 17)],
            "timing": ["after_close"],
            "reaction_date": [date(2024, 1, 18)],
        }
    )
