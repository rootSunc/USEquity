"""Point-in-time universes: listed common stocks, listed ETFs, and the liquid names."""

from __future__ import annotations

from datetime import UTC, date, datetime

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError

from usequity import REGISTRY, USLake
from usequity.query.universe import members, spans

D1, D2, D3 = date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4)


def _frame(rows, schema):
    return pl.DataFrame(rows).cast(schema) if rows else pl.DataFrame(schema=schema)


def test_listed_pools_follow_the_security_type_of_each_interval():
    securities = pl.DataFrame(
        {
            "security_id": ["S1", "S2", "S3"],
            "asset_type": ["CS", "ETF", "CS"],
        }
    )
    history = pl.DataFrame(
        {
            "symbol": ["FB", "META", "SPY", "OLD"],
            "start_date": [
                date(2012, 5, 18),
                date(2022, 6, 9),
                date(1993, 1, 29),
                date(2010, 1, 1),
            ],
            "end_date": [date(2022, 6, 8), None, None, date(2011, 1, 1)],
            "security_id": ["S1", "S1", "S2", "S3"],
        }
    )
    common = spans("listed_common", securities, history)
    assert set(common["symbol"].to_list()) == {"FB", "META", "OLD"}
    etf = spans("listed_etf", securities, history)
    assert etf["symbol"].to_list() == ["SPY"]
    found = members("listed_common", securities, history, date(2022, 6, 9), date(2022, 6, 9))
    assert found["entity"].to_list() == ["META"]
    assert found.columns == ["entity", "first", "last"]


def test_liquid_uses_the_previous_sessions_and_breaks_ties_by_symbol():
    bars = pl.DataFrame(
        {
            "trade_date": [D1, D1, D2, D2, D3, D3],
            "symbol": ["AAA", "BBB", "AAA", "BBB", "AAA", "BBB"],
            "close": [10.0, 1.0, 10.0, 50.0, 10.0, 1.0],
            "volume": [1.0, 1.0, 1.0, 2.0, 1.0, 1.0],
        }
    )
    # D2 sees only D1: AAA 10 beats BBB 1. D3 sees D1+D2: BBB 101 beats AAA 20.
    found = spans(
        "liquid",
        pl.DataFrame(),
        pl.DataFrame(),
        bars=bars,
        sessions=[D1, D2, D3],
        trailing=2,
        count=1,
    )
    assert found.sort("start_date").rows() == [("AAA", D2, D2), ("BBB", D3, D3)]
    with pytest.raises(ValueError, match="unknown universe"):
        spans("listed_all", pl.DataFrame(), pl.DataFrame())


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
                    "symbol": ["AAA", "SPY"],
                    "asset_type": ["CS", "ETF"],
                    "active": [True, True],
                }
            ),
        )
        write.put(
            "security_attributes",
            pl.DataFrame(
                {
                    "symbol": ["AAA", "SPY"],
                    "start_date": [D1, D1],
                    "end_date": [None, None],
                    "security_id": ["S1", "S2"],
                    "basis": ["directory", "directory"],
                }
            ),
        )
        write.put(
            "daily_bars",
            pl.DataFrame(
                {
                    "trade_date": [D1, D1, D2, D2],
                    "symbol": ["AAA", "SPY", "AAA", "SPY"],
                    "close": [10.0, 20.0, 11.0, 21.0],
                    "volume": [100.0, 5.0, 100.0, 5.0],
                }
            ),
        )
        write.put(
            "trading_calendar",
            pl.DataFrame(
                {
                    "trade_date": [D1, D2, D3],
                    "open_at": [opened, opened, opened],
                    "close_at": [closed, closed, closed],
                    "early_close": [False, False, False],
                }
            ),
        )
        write.commit()
    return made


def test_load_keeps_the_rows_in_the_pool_on_that_day(lake):
    common = lake.load("daily_bars", universe="listed_common")
    assert common["symbol"].to_list() == ["AAA", "AAA"]
    assert common["security_id"].to_list() == ["S1", "S1"]
    etf = lake.load("daily_bars", universe="listed_etf", columns=["symbol", "close"])
    assert etf.select("symbol", "close").rows() == [("SPY", 20.0), ("SPY", 21.0)]
    # One prior session, and the count is larger than the lake: both names qualify on D2.
    liquid = lake.load("daily_bars", universe="liquid", start=D2, end=D2, columns=["symbol"])
    assert sorted(liquid["symbol"].to_list()) == ["AAA", "SPY"]
    with pytest.raises(ValueError, match="not keyed by ticker and day"):
        lake.load("securities", universe="listed_common")


def test_liquid_load_warms_up_before_start_and_excludes_the_current_session(lake):
    symbols = [f"T{index:04}" for index in range(1001)]
    rows = (
        pl.DataFrame({"trade_date": [D1, D2]})
        .join(pl.DataFrame({"symbol": symbols}), how="cross")
        .with_columns(
            close=pl.when((pl.col("trade_date") == D2) & (pl.col("symbol") == symbols[-1]))
            .then(10000.0)
            .otherwise(100.0),
            volume=pl.lit(1000.0),
        )
    )
    with lake.write("liquidity") as write:
        write.put("daily_bars", rows)
        write.commit()

    result = lake.load("daily_bars", universe="liquid", start=D2, end=D2, columns=["symbol"])
    assert set(result["symbol"]) == set(symbols[:-1])


def test_universe_membership_uses_the_same_snapshot_as_the_facts(lake):
    with lake.write("reclassify") as write:
        write.put(
            "securities",
            pl.DataFrame(
                {"security_id": ["S1"], "symbol": ["AAA"], "asset_type": ["ETF"], "active": [True]}
            ),
        )
        commit = write.commit()

    assert lake.load("daily_bars", universe="listed_common", start=D2).is_empty()
    prior = lake.load(
        "daily_bars",
        universe="listed_common",
        start=D2,
        columns=["close"],
        snapshot=commit.snapshot - 1,
    )
    assert prior["close"].to_list() == [11.0]


def test_market_cap_load_excludes_flagged_share_counts_and_matches_sql(lake):
    """Python load(..., universe='market_cap') must apply flags & shares_per_security like SQL."""
    from usequity.query.sql import views

    symbols = [f"C{index:04}" for index in range(1001)]
    sec_ids = [f"SEC{index:04}" for index in range(1001)]
    bars = (
        pl.DataFrame({"trade_date": [D1, D2]})
        .join(pl.DataFrame({"symbol": symbols}), how="cross")
        .with_columns(close=pl.lit(10.0), volume=pl.lit(1000.0))
    )
    # SEC0000 has a huge unit_error share count that would rank #1 if flags were dropped,
    # while SEC0001..SEC1000 are valid common stocks (1000 names).
    # SEC0001 uses shares_per_security=10 so its listed security count is scaled down.
    shares_rows = {
        "cik": [f"{index:010}" for index in range(len(sec_ids))],
        "security_id": sec_ids,
        "filed": [date(2023, 12, 15)] * len(sec_ids),
        "as_of_date": [date(2023, 12, 1)] * len(sec_ids),
        "shares": [1e15] + [1_000_000.0] * 1000,
        "accepted_at": [datetime(2023, 12, 15, 22, 0, tzinfo=UTC)] * len(sec_ids),
        "accession": [f"0000000000-23-{index:06}" for index in range(len(sec_ids))],
        "share_class": [""] * len(sec_ids),
        "basis": ["cover_symbol"] * len(sec_ids),
        "flags": [["unit_error"]] + [[] for _ in range(1000)],
        "shares_per_security": [None, 10.0] + [None] * 999,
    }
    with lake.write("market_cap_flags") as write:
        write.put(
            "securities",
            pl.DataFrame(
                {
                    "security_id": sec_ids,
                    "symbol": symbols,
                    "asset_type": ["CS"] * len(sec_ids),
                    "active": [True] * len(sec_ids),
                }
            ),
        )
        write.put(
            "security_attributes",
            pl.DataFrame(
                {
                    "symbol": symbols,
                    "start_date": [D1] * len(sec_ids),
                    "end_date": [None] * len(sec_ids),
                    "security_id": sec_ids,
                    "basis": ["directory"] * len(sec_ids),
                }
            ),
        )
        write.put("daily_bars", bars)
        write.put("shares_outstanding", pl.DataFrame(shares_rows))
        write.commit()

    loaded = lake.load("daily_bars", universe="market_cap", start=D2, end=D2, columns=["symbol"])
    py_syms = set(loaded["symbol"].to_list())
    assert "C0000" not in py_syms
    assert py_syms == set(symbols[1:])

    with views(lake) as v:
        sql_syms = set(
            v.frame(f"SELECT entity FROM market_cap_members(DATE '{D2}', DATE '{D2}')")[
                "entity"
            ].to_list()
        )
    assert py_syms == sql_syms

    # Public universe_members API supports configurable top-N count and returns security_id
    top5 = lake.universe_members("market_cap", start=D2, end=D2, count=5)
    assert top5.columns == ["symbol", "security_id", "start_date", "end_date"]
    assert top5.height == 5
    assert "C0000" not in top5["symbol"].to_list()
    assert top5["security_id"].null_count() == 0
