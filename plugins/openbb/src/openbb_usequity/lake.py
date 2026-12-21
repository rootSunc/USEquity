"""Daily bars from the local lake, in the columns OpenBB's historical model uses."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from usequity import lake_root, open_lake


def historical(
    symbol: str,
    start: date | str | None = None,
    end: date | str | None = None,
    *,
    root: str | Path | None = None,
) -> list[dict]:
    """The stored bars of the security *symbol* names."""
    lake = open_lake(lake_root(root))
    frame = lake.load(
        "daily_bars",
        symbols=[symbol],
        start=start,
        end=end,
        columns=["trade_date", "symbol", "open", "high", "low", "close", "volume"],
    )
    rows = []
    for row in frame.iter_rows(named=True):
        rows.append(
            {
                "date": row["trade_date"],
                "symbol": row["symbol"],
                "open": row["open"],
                "high": row["high"],
                "low": row["low"],
                "close": row["close"],
                "volume": row["volume"],
            }
        )
    return rows
