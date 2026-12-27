"""USLake.scan collects what load returns, including identity, adjustment and universe."""

from __future__ import annotations

from datetime import UTC, date, datetime

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError

from usequity import REGISTRY, USLake

D1, D2 = date(2024, 1, 2), date(2024, 1, 3)


@pytest.fixture
def lake(tmp_path):
    try:
        made = USLake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))
    opened = datetime(2024, 1, 2, 14, 30, tzinfo=UTC)
    closed = datetime(2024, 1, 2, 21, 0, tzinfo=UTC)
    with made.write("seed") as write:
        write.put(
            "securities",
            pl.DataFrame(
                {
                    "security_id": ["S1", "S2"],
                    "symbol": ["NEW", "SPY"],
                    "asset_type": ["CS", "ETF"],
                    "active": [True, True],
                }
            ),
        )
        write.put(
            "security_attributes",
            pl.DataFrame(
                {
                    "symbol": ["OLD", "NEW", "SPY"],
                    "start_date": [D1, D2, D1],
                    "end_date": [D1, None, None],
                    "security_id": ["S1", "S1", "S2"],
                    "basis": ["directory", "directory", "directory"],
                }
            ),
        )
        write.put(
            "daily_bars",
            pl.DataFrame(
                {
                    "trade_date": [D1, D2, D1, D2],
                    "symbol": ["OLD", "NEW", "SPY", "SPY"],
                    "close": [10.0, 5.0, 20.0, 21.0],
                    "volume": [100.0, 200.0, 5.0, 5.0],
                }
            ),
        )
        write.put(
            "adj_factors",
            pl.DataFrame(
                {
                    "ex_date": [D2],
                    "symbol": ["NEW"],
                    "price_factor": [0.5],
                    "share_factor": [0.5],
                    "dividend_factor": [1.0],
                    "flags": [[]],
                },
                schema_overrides={"flags": pl.List(pl.String)},
            ),
        )
        write.put(
            "trading_calendar",
            pl.DataFrame(
                {
                    "trade_date": [D1, D2],
                    "open_at": [opened, opened],
                    "close_at": [closed, closed],
                    "early_close": [False, False],
                }
            ),
        )
        write.put(
            "filings",
            pl.DataFrame(
                {
                    "cik": ["0000320193"],
                    "accession": ["0001-24-000001"],
                    "form": ["10-Q"],
                    "filed": [date(2024, 3, 1)],
                    "accepted_at": [datetime(2024, 3, 1, 21, 0, tzinfo=UTC)],
                }
            ),
        )
        write.commit()
    return made


def test_scan_collects_what_load_returns(lake):
    cases = [
        {"symbols": ["NEW"]},
        {"symbols": ["NEW"], "adjust": "qfq"},
        {"universe": "listed_common"},
        {"universe": "listed_etf", "columns": ["symbol", "close"]},
    ]
    for options in cases:
        loaded = lake.load("daily_bars", **options)
        scanned = lake.scan("daily_bars", **options).collect()
        assert scanned.equals(loaded), options


def test_scan_of_an_issuer_dataset_matches_load(lake):
    loaded = lake.load("filings", as_of=date(2024, 3, 1))
    scanned = lake.scan("filings", as_of=date(2024, 3, 1)).collect()
    assert scanned.equals(loaded)


def test_scan_lazy_filters_stored_rows(lake):
    with lake.scan("trading_calendar") as found:
        days = found.lazy().select("trade_date").collect()
    assert days["trade_date"].to_list() == [D1, D2]
