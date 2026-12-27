"""Invented January market with departures before and after the formation date."""

from __future__ import annotations

import argparse
from datetime import UTC, date, datetime, time
from pathlib import Path

import polars as pl

from usequity import REGISTRY, USLake, open_lake
from usequity.datasets.returns.spec import DELISTING_RETURN_ESTIMATED, DELISTING_RETURN_MISSING

__all__ = ["SESSIONS", "build", "delisting_summary"]

#: January 2024 sessions, without the 15th (Martin Luther King Jr. Day).
SESSIONS = tuple(
    date(2024, 1, day) for day in range(2, 32) if date(2024, 1, day).weekday() < 5 and day != 15
)

WIN, LOSE, DEAD = "WIN", "LOSE", "DEAD"
WIN_ID, LOSE_ID, DEAD_ID = "S_WIN", "S_LOSE", "S_DEAD"
DEAD_LAST = date(2024, 1, 12)
LATE, LATE_ID, LATE_LAST = "LATE", "S_LATE", date(2024, 1, 24)
LAST = {DEAD: DEAD_LAST, LATE: LATE_LAST}


def example_options(argv: list[str] | None = None) -> dict:
    """Common date bounds and snapshot selection for the three example scripts."""
    parser = argparse.ArgumentParser()
    parser.add_argument("root", nargs="?", type=Path)
    parser.add_argument("--start", type=date.fromisoformat)
    parser.add_argument("--end", type=date.fromisoformat)
    parser.add_argument("--snapshot", type=int)
    args = parser.parse_args(argv)
    if args.start and args.end and args.end < args.start:
        parser.error("--end precedes --start")
    if args.root is None:
        args.root = Path("sample-lake")
        if not (args.root / "catalog.sqlite").is_file():
            build(args.root)
    return vars(args)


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


def delisting_summary(root: str | Path) -> dict:
    """Compare daily equal-weight returns with and without delisting payouts on *root*."""
    lake = open_lake(root)
    returns = lake.load("returns", universe="listed_common")
    known = pl.col("delisting_return").is_finite().fill_null(False)
    missing = pl.col("flags").list.contains(DELISTING_RETURN_MISSING).fill_null(False)
    estimate = pl.col("flags").list.contains(DELISTING_RETURN_ESTIMATED).fill_null(False)
    valid = pl.col("ret").is_finite().fill_null(False)
    sample = returns.filter(valid & ~missing & (known | pl.col("delisting_return").is_null()))
    daily = (
        sample.group_by("trade_date")
        .agg(
            (1 + pl.col("ret")).mean().alias("baseline"),
            ((1 + pl.col("ret")) * (1 + pl.col("delisting_return").fill_null(0)))
            .mean()
            .alias("adjusted"),
        )
        .sort("trade_date")
    )
    events = (
        sample.filter(known)
        .select("trade_date", "symbol", "ret", "delisting_return", "delisting_basis")
        .sort("trade_date", "symbol")
        .to_dicts()
    )
    return {
        "without": daily["baseline"].product() - 1 if daily.height else None,
        "with": daily["adjusted"].product() - 1 if daily.height else None,
        "sessions": daily.height,
        "securities": sample["security_id"].n_unique(),
        "estimated": sample.filter(known & estimate).height,
        "events": events,
    }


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
            "security_id": [WIN_ID, LOSE_ID, DEAD_ID, LATE_ID],
            "symbol": [WIN, LOSE, DEAD, LATE],
            "name": ["Winner Inc", "Laggard Inc", "Gone Inc", "Later Inc"],
            "asset_type": ["CS"] * 4,
            "type_basis": ["vendor"] * 4,
            "exchange": ["NYSE"] * 4,
            "cik": ["0000000001", "0000000002", "0000000003", "0000000004"],
            "figi": [None] * 4,
            "share_class_figi": [None] * 4,
            "figi_source": [None] * 4,
            "active": [True, True, False, False],
            "delist_date": [None, None, DEAD_LAST, LATE_LAST],
            "source": ["sample"] * 4,
            "cik_check": ["ok"] * 4,
            "vendor_cik": [None] * 4,
        }
    )


def _attributes() -> pl.DataFrame:
    start = SESSIONS[0]
    return pl.DataFrame(
        {
            "symbol": [WIN, LOSE, DEAD, LATE],
            "start_date": [start] * 4,
            "end_date": [None, None, DEAD_LAST, LATE_LAST],
            "security_id": [WIN_ID, LOSE_ID, DEAD_ID, LATE_ID],
            "name": ["Winner Inc", "Laggard Inc", "Gone Inc", "Later Inc"],
            "asset_type": ["CS"] * 4,
            "exchange": ["NYSE"] * 4,
            "basis": ["directory"] * 4,
            "start_basis": ["stated"] * 4,
            "status": ["listed", "listed", "delisted", "delisted"],
            "line": ["regular"] * 4,
        }
    )


def _path(symbol: str, sessions: list[date]) -> list[tuple[date, float]]:
    price = 10.0
    step = {WIN: 1.02, LOSE: 0.99, DEAD: 1.01, LATE: 1.005}[symbol]
    rows = []
    for day in sessions:
        if symbol in LAST and day > LAST[symbol]:
            break
        rows.append((day, round(price, 4)))
        price *= step
    return rows


def _bars(sessions: list[date]) -> pl.DataFrame:
    rows = []
    for symbol in (WIN, LOSE, DEAD, LATE):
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
    for symbol in (WIN, LOSE, DEAD, LATE):
        path = _path(symbol, sessions)
        previous = None
        for day, close in path:
            ret = None if previous is None else close / previous[1] - 1
            terminal = day == LAST.get(symbol)
            delist = {DEAD: -0.5, LATE: 0.0}.get(symbol) if terminal else None
            rows.append(
                {
                    "trade_date": day,
                    "symbol": symbol,
                    "prev_date": None if previous is None else previous[0],
                    "ret": ret,
                    "retx": ret,
                    "delisting_return": delist,
                    "delisting_basis": ("cash_merger" if symbol == DEAD else "last_close")
                    if terminal
                    else None,
                    "flags": ["delisting_return_estimated"] if terminal and symbol == LATE else [],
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
