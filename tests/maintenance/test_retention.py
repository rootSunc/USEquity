"""Retention frees what no kept snapshot uses, and keeps what reads and refresh times need."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError

from usequity import REGISTRY, USLake, health
from usequity.maintenance import retention


@pytest.fixture
def lake(tmp_path):
    try:
        return USLake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))


def _bars(day: date, close: float) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "trade_date": [day],
            "symbol": ["AAA"],
            "open": [close],
            "high": [close],
            "low": [close],
            "close": [close],
            "volume": [1.0],
            "vwap": [None],
            "trades": [1],
            "source": ["alpaca"],
            "flags": [[]],
        },
        schema_overrides={"vwap": pl.Float64, "flags": pl.List(pl.String)},
    )


def test_superseded_files_go_and_reads_and_refresh_times_stay(lake):
    with lake.write("identity") as write:
        write.put(
            "security_attributes",
            pl.DataFrame(
                {
                    "symbol": ["AAA"],
                    "start_date": [date(1970, 1, 1)],
                    "end_date": [None],
                    "security_id": ["US1"],
                    "basis": ["directory"],
                },
                schema_overrides={"end_date": pl.Date},
            ),
        )
        write.commit()
    for close in (10.0, 11.0, 12.0):  # the same month rewritten three times
        with lake.write() as write:
            write.put("daily_bars", _bars(date(2026, 11, 13), close))
            write.commit()
    files = lambda: sorted((lake.root / "data").rglob("*.parquet"))  # noqa: E731
    before = len(files())
    refreshed = health.refreshed_on(lake, "security_attributes")
    later = datetime.now(UTC) + timedelta(days=30)
    done = retention.apply(lake, keep_days=7, grace_hours=0, now=later)
    assert done.expired >= 2 and done.skipped is None
    assert len(files()) < before
    assert lake.load("daily_bars")["close"].to_list() == [12.0]
    assert lake.load("security_attributes")["security_id"].to_list() == ["US1"]
    # Its revision is now read from a later snapshot; its time is its own record's.
    assert health.refreshed_on(lake, "security_attributes") == refreshed
    # Retention settles: once its own bookkeeping is done, a run changes nothing.
    retention.apply(lake, keep_days=7, grace_hours=0, now=later)
    assert retention.apply(lake, keep_days=7, grace_hours=0, now=later).expired == 0
