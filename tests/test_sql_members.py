"""Universe membership macros return what ``load(..., universe=...)`` keeps."""

from __future__ import annotations

from datetime import UTC, date, datetime

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError

from usequity import REGISTRY, USLake, sql

D1, D2, D3, D4 = date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4), date(2024, 1, 5)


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
                    "security_id": ["S1", "S2", "S3"],
                    "symbol": ["AAA", "SPY", "BBX"],
                    "asset_type": ["CS", "ETF", "CS"],
                    "active": [True, True, True],
                }
            ),
        )
        write.put(
            "security_attributes",
            pl.DataFrame(
                {
                    "symbol": ["AAA", "SPY", "BBB", "BBX"],
                    "start_date": [D1, D1, D1, D3],
                    "end_date": [None, None, D2, None],
                    "security_id": ["S1", "S2", "S3", "S3"],
                    "basis": ["directory"] * 4,
                    "line": ["regular"] * 4,
                }
            ),
        )
        write.put(
            "daily_bars",
            pl.DataFrame(
                {
                    "trade_date": [D1, D1, D1, D2, D2, D2, D3, D3, D3, D4, D4, D4],
                    "symbol": [
                        "AAA",
                        "SPY",
                        "BBB",
                        "AAA",
                        "SPY",
                        "BBB",
                        "AAA",
                        "SPY",
                        "BBX",
                        "AAA",
                        "SPY",
                        "BBX",
                    ],
                    "close": [10.0, 20.0, 30.0, 10.0, 21.0, 30.0, 10.0, 22.0, 1.0, 10.0, 23.0, 1.0],
                    "volume": [
                        100.0,
                        5.0,
                        10.0,
                        100.0,
                        5.0,
                        10.0,
                        100.0,
                        5.0,
                        10.0,
                        100.0,
                        5.0,
                        10.0,
                    ],
                }
            ),
        )
        write.put(
            "trading_calendar",
            pl.DataFrame(
                {
                    "trade_date": [D1, D2, D3, D4],
                    "open_at": [opened, opened, opened, opened],
                    "close_at": [closed, closed, closed, closed],
                    "early_close": [False, False, False, False],
                }
            ),
        )
        write.put(
            "shares_outstanding",
            pl.DataFrame(
                {
                    "cik": ["1", "2", "2"],
                    "accession": ["a", "b", "c"],
                    "form": ["10-Q", "10-Q", "10-Q"],
                    "filed": [date(2023, 12, 1), date(2023, 12, 1), D3],
                    "accepted_at": [
                        datetime(2023, 12, 1, 21, 0, tzinfo=UTC),
                        datetime(2023, 12, 1, 21, 0, tzinfo=UTC),
                        datetime(2024, 1, 4, 21, 0, tzinfo=UTC),
                    ],
                    "share_class": ["A", "B", "B"],
                    "as_of_date": [date(2023, 9, 30)] * 3,
                    "shares": [100.0, 100.0, 1.0],
                    "security_id": ["S1", "S3", "S3"],
                    "symbol": ["AAA", "BBB", "BBX"],
                    "basis": ["cover_symbol"] * 3,
                    "source": ["sec_notes"] * 3,
                    "flags": [[], [], []],
                },
                schema_overrides={"flags": pl.List(pl.String)},
            ),
        )
        write.commit()
    return made


def _kept(lake, universe, start=None, end=None):
    loaded = lake.load("daily_bars", universe=universe, start=start, end=end).select(
        "trade_date", "symbol"
    )
    start_sql = "NULL" if start is None else f"DATE '{start.isoformat()}'"
    end_sql = "NULL" if end is None else f"DATE '{end.isoformat()}'"
    made = sql.query(
        lake,
        "SELECT b.trade_date, b.symbol FROM daily_bars b "
        f"JOIN members('{universe}', {start_sql}, {end_sql}) m "
        "ON b.symbol = m.entity AND b.trade_date >= m.first "
        "AND (m.last IS NULL OR b.trade_date <= m.last) "
        f"WHERE ({start_sql} IS NULL OR b.trade_date >= {start_sql}) "
        f"AND ({end_sql} IS NULL OR b.trade_date <= {end_sql})",
    )
    return loaded.sort("trade_date", "symbol"), made.sort("trade_date", "symbol")


def test_listed_members_match_load(lake):
    for universe in ("listed_common", "listed_etf"):
        loaded, made = _kept(lake, universe)
        assert made.equals(loaded), universe
    loaded, made = _kept(lake, "listed_common", start=D3, end=D3)
    assert made.equals(loaded)
    assert loaded["symbol"].to_list() == ["AAA", "BBX"]


def test_liquid_members_match_load(lake):
    loaded, made = _kept(lake, "liquid", start=D2, end=D4)
    assert made.equals(loaded)
    assert set(loaded["symbol"]) <= {"AAA", "SPY", "BBB", "BBX"}


def test_market_cap_members_match_load_and_do_not_look_ahead(lake):
    loaded, made = _kept(lake, "market_cap")
    assert made.equals(loaded)
    # The first session has no previous close, so the pool is empty that day.
    assert loaded.filter(pl.col("trade_date") == D1).is_empty()
    assert set(loaded.filter(pl.col("trade_date") == D2)["symbol"].to_list()) == {"AAA", "BBB"}


def test_members_dispatcher_matches_the_named_macro(lake):
    named = sql.query(lake, "SELECT * FROM listed_common_members(NULL, NULL)")
    dispatched = sql.query(lake, "SELECT * FROM members('listed_common', NULL, NULL)")
    assert named.sort("entity", "first").equals(dispatched.sort("entity", "first"))
    assert sql.query(lake, "SELECT * FROM members('listed_etf', NULL, NULL)")[
        "entity"
    ].to_list() == ["SPY"]


def test_an_unknown_universe_is_empty(lake):
    assert sql.query(lake, "SELECT * FROM members('listed_all', NULL, NULL)").is_empty()
