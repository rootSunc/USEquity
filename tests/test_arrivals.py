"""A daily publication records when a session's rows first reached the lake."""

from __future__ import annotations

from datetime import date

import polars as pl
import pytest
from equitylake_core.arrivals import recorded
from equitylake_core.extensions import ExtensionUnavailableError
from equitylake_core.lake import Lake

from usequity.market import REGISTRY

FRIDAY, MONDAY = date(2026, 11, 13), date(2026, 11, 16)


@pytest.fixture
def lake(tmp_path):
    try:
        return Lake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))


def _bars(day: date, symbol: str = "AAA") -> pl.DataFrame:
    return pl.DataFrame(
        {
            "trade_date": [day],
            "symbol": [symbol],
            "open": [10.0],
            "high": [12.0],
            "low": [9.0],
            "close": [10.5],
            "volume": [100],
            "vwap": [10.4],
            "trades": [7],
            "source": ["alpaca"],
            "flags": [[]],
            "last": [10.5],
            "close_basis": ["last_sale"],
        }
    )


def test_a_later_session_is_an_arrival_and_an_earlier_rewrite_is_not(lake):
    with lake.write("friday") as write:
        write.put("daily_bars", _bars(FRIDAY))
        write.commit()
    with lake.write("rewrite") as write:
        write.put("daily_bars", _bars(date(2026, 11, 12)))
        write.commit()
    with lake.write("monday") as write:
        write.put("daily_bars", _bars(MONDAY))
        write.commit()

    with lake.catalog() as catalog:
        rows = recorded(catalog).sort("period")
    assert rows.select("dataset", "period", "baseline", "run").rows() == [
        ("daily_bars", "2026-11-13", True, "friday"),
        ("daily_bars", "2026-11-16", False, "monday"),
    ]
