"""market_breadth: split-neutral breadth derivation and lake integration."""

from __future__ import annotations

from datetime import date, timedelta

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError

from usequity import REGISTRY, USLake
from usequity.datasets.market_breadth import derive
from usequity.health import Report
from usequity.steps import derivations
from usequity.steps.breadth import rederive
from usequity.steps.run import finish_prices


def _sessions(n: int, start: date = date(2024, 1, 2)) -> list[date]:
    days: list[date] = []
    cur = start
    while len(days) < n:
        if cur.weekday() < 5:
            days.append(cur)
        cur += timedelta(days=1)
    return days


def test_derive_tracks_renames_ignores_splits_and_excludes_etfs():
    days = _sessions(260)
    # s-up: steady +0.5% total return every day, renames OLD -> NEW on day 120,
    # and executes a 10:1 forward split on day 210 (raw close drops 10x, ret stays +0.005).
    # s-dn: steady -0.5% total return every day (always below SMAs & at 52w low).
    # s-etf: ETF, must be excluded from equity breadth.
    securities = pl.DataFrame(
        {
            "security_id": ["s-up", "s-dn", "s-etf"],
            "asset_type": ["CS", "ADRC", "ETF"],
        }
    )
    history = pl.DataFrame(
        [
            {
                "symbol": "OLD",
                "security_id": "s-up",
                "start_date": days[0],
                "end_date": days[119],
                "line": "regular",
            },
            {
                "symbol": "NEW",
                "security_id": "s-up",
                "start_date": days[120],
                "end_date": None,
                "line": "regular",
            },
            {
                "symbol": "DN",
                "security_id": "s-dn",
                "start_date": days[0],
                "end_date": None,
                "line": "regular",
            },
            {
                "symbol": "SPY",
                "security_id": "s-etf",
                "start_date": days[0],
                "end_date": None,
                "line": "regular",
            },
        ],
        schema_overrides={"start_date": pl.Date, "end_date": pl.Date},
    )

    bar_rows = []
    ret_rows = []
    up_close = 100.0
    dn_close = 100.0
    for i, d in enumerate(days):
        tkr_up = "OLD" if i < 120 else "NEW"
        if i > 0:
            up_close = up_close * 1.005
            if i == 210:
                up_close = up_close / 10.0  # 10:1 forward split on raw close
            dn_close = dn_close * 0.995
        bar_rows.append({"trade_date": d, "symbol": tkr_up, "close": up_close})
        bar_rows.append({"trade_date": d, "symbol": "DN", "close": dn_close})
        bar_rows.append({"trade_date": d, "symbol": "SPY", "close": 500.0 + i})
        ret_rows.append({"trade_date": d, "symbol": tkr_up, "ret": None if i == 0 else 0.005})
        ret_rows.append({"trade_date": d, "symbol": "DN", "ret": None if i == 0 else -0.005})
        ret_rows.append({"trade_date": d, "symbol": "SPY", "ret": None if i == 0 else 0.002})

    out = derive(pl.DataFrame(bar_rows), pl.DataFrame(ret_rows), securities, history)
    assert out.height == 260
    # Only CS + ADRC counted (not ETF SPY)
    assert set(out["total_count"]) == {2}

    # On day 255 (after both rename on day 120 and 10:1 split on day 210):
    row = out.filter(pl.col("trade_date") == days[255]).to_dicts()[0]
    assert row["advance_count"] == 1
    assert row["decline_count"] == 1
    assert row["advance_ratio"] == pytest.approx(0.5)
    # s-up remained continuously above SMA50, SMA200, and at 52w high despite rename & 10:1 split!
    assert row["above_sma50_total"] == 2 and row["above_sma50_count"] == 1
    assert row["above_sma50_share"] == pytest.approx(0.5)
    assert row["above_sma200_total"] == 2 and row["above_sma200_count"] == 1
    assert row["above_sma200_share"] == pytest.approx(0.5)
    assert row["new_52w_total"] == 2
    assert row["new_high_52w_count"] == 1 and row["new_high_52w_share"] == pytest.approx(0.5)
    assert row["new_low_52w_count"] == 1 and row["new_low_52w_share"] == pytest.approx(0.5)


@pytest.fixture
def lake(tmp_path):
    try:
        return USLake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))


def test_rederive_commits_market_breadth_and_clears_pending(lake):
    days = _sessions(60)
    with lake.write("seed") as write:
        write.put(
            "securities",
            pl.DataFrame(
                {
                    "security_id": ["s1", "s2"],
                    "symbol": ["AAA", "BBB"],
                    "name": ["Alpha", "Beta"],
                    "asset_type": ["CS", "CS"],
                    "exchange": ["XNAS", "XNAS"],
                    "cik": ["0000000001", "0000000002"],
                    "figi": [None, None],
                    "share_class_figi": [None, None],
                    "delist_date": [None, None],
                    "source": ["massive", "massive"],
                    "cik_check": [None, None],
                    "vendor_cik": [None, None],
                },
                schema_overrides={"delist_date": pl.Date},
            ),
        )
        write.put(
            "security_attributes",
            pl.DataFrame(
                {
                    "symbol": ["AAA", "BBB"],
                    "start_date": [days[0], days[0]],
                    "end_date": [None, None],
                    "security_id": ["s1", "s2"],
                    "name": ["Alpha", "Beta"],
                    "asset_type": ["CS", "CS"],
                    "basis": ["directory", "directory"],
                    "start_basis": ["stated", "stated"],
                    "status": ["listed", "listed"],
                    "line": ["regular", "regular"],
                },
                schema_overrides={"start_date": pl.Date, "end_date": pl.Date},
            ),
        )
        bars = []
        for i, d in enumerate(days):
            bars.append(
                {
                    "trade_date": d,
                    "symbol": "AAA",
                    "open": 10.0 + i * 0.1,
                    "high": 10.2 + i * 0.1,
                    "low": 9.9 + i * 0.1,
                    "close": 10.0 + i * 0.1,
                    "volume": 1000.0,
                    "vwap": 10.0 + i * 0.1,
                    "trades": 10,
                    "source": "massive",
                    "flags": [],
                }
            )
            bars.append(
                {
                    "trade_date": d,
                    "symbol": "BBB",
                    "open": 20.0 - i * 0.1,
                    "high": 20.1 - i * 0.1,
                    "low": 19.9 - i * 0.1,
                    "close": 20.0 - i * 0.1,
                    "volume": 1000.0,
                    "vwap": 20.0 - i * 0.1,
                    "trades": 10,
                    "source": "massive",
                    "flags": [],
                }
            )
        write.put("daily_bars", pl.DataFrame(bars, schema_overrides={"flags": pl.List(pl.String)}))
        write.commit()

    assert "market_breadth" in derivations.pending(lake)
    report = Report()
    rederive(lake, report)
    assert len(report.commits) == 1
    assert not derivations.due(lake, "market_breadth")
    # Running the full price-step pipeline clears upstream returns and all downstream pending state.
    finish_prices(lake, Report())
    assert derivations.pending(lake) == []

    stored = lake.load("market_breadth")
    assert stored.height == 60
    last = stored.sort("trade_date").tail(1).to_dicts()[0]
    assert last["total_count"] == 2
    assert last["above_sma50_share"] == pytest.approx(0.5)
    assert last["above_sma200_share"] is None
