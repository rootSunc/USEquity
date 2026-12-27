"""Universe membership macros return what ``load(..., universe=...)`` keeps."""

from __future__ import annotations

from datetime import UTC, date, datetime

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError

from usequity import REGISTRY, USLake
from usequity.query import sql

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
    assert loaded.filter(trade_date=D3)["symbol"].to_list() == ["AAA", "BBX", "SPY"]
    named = sql.query(lake, f"SELECT * FROM liquid_members(DATE '{D3}', DATE '{D3}')")
    assert named.sort("entity").rows() == [(s, D3, D3) for s in ("AAA", "BBX", "SPY")]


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


def _liquidity_results(days, history, bars, start, end, trailing, count):
    import duckdb

    from usequity.query.universe import members

    python = members(
        "liquid",
        pl.DataFrame(),
        history,
        start,
        end,
        bars=bars,
        sessions=days,
        trailing=trailing,
        count=count,
    )
    with duckdb.connect() as con:
        con.register("trading_calendar", pl.DataFrame({"trade_date": days}))
        con.register("_universe_identity", history)
        con.register("daily_bars", bars)
        con.execute(sql._liquid_macro(trailing, count))
        actual = con.sql(f"""SELECT * FROM liquid_members(
            start_date := DATE '{start}', end_date := DATE '{end}')""").pl()

    def expand(runs):
        return [(d, s) for d in days for s, a, b in runs.rows() if a <= d <= b]

    assert python.sort("entity", "first").equals(actual.sort("entity", "first"))
    return sorted(expand(python))


def test_liquidity_renames_reuse_delisting_and_missing_sessions():
    # A remains eligible without a bar on D2. B gets OLD with no inherited volume.
    history = pl.DataFrame(
        {
            "symbol": ["OLD", "NEW", "OLD", "PEER", "GONE", "WI", "UNRESOLVED"],
            "start_date": [D1, D2, D2, None, D1, D1, D1],
            "end_date": [D1, None, None, None, D1, None, None],
            "security_id": ["A", "A", "B", "C", "D", "C", None],
            "line": ["regular"] * 5 + ["when_issued", "regular"],
        }
    )
    bars = pl.DataFrame(
        [
            (D1, "OLD", 10),
            (D1, "PEER", 9),
            (D1, "GONE", 80),
            (D1, "WI", 99),
            (D1, "UNRESOLVED", 80),
            (D1, "WATCH", 1),
            (D2, "OLD", 8),
            (D2, "PEER", 1),
            (D2, "GONE", 120),
            (D3, "NEW", 2),
            (D4, "NEW", 500),
        ],
        schema=["trade_date", "symbol", "volume"],
        orient="row",
    ).with_columns(close=pl.lit(1.0))

    def found(count, start=D1):
        return _liquidity_results([D1, D2, D3, D4], history, bars, start, D4, 2, count)

    # D2 NEW 10 beats PEER 9. D3 both score 10. D4 only D2 and D3 count.
    assert found(1) == [(D2, "NEW"), (D3, "NEW"), (D4, "OLD")]
    assert found(9, D2) == [
        (D2, "NEW"),
        (D2, "PEER"),
        (D2, "WATCH"),
        (D3, "NEW"),
        (D3, "OLD"),
        (D3, "PEER"),
        (D3, "WATCH"),
        (D4, "NEW"),
        (D4, "OLD"),
        (D4, "PEER"),
    ]


def test_liquidity_matches_a_direct_sum_across_21_sessions_and_block_boundaries():
    from datetime import timedelta
    from random import Random

    rng = Random(95)
    days = [D1 + timedelta(days=i) for i in range(400)]
    days = [d for d in days if d.weekday() < 5]
    # The change falls at the boundary of the rolling implementation's blocks.
    history = pl.DataFrame(
        {
            "symbol": ["Z", "A", "Z", "B", "C"],
            "security_id": ["1", "1", "2", "3", "4"],
            "start_date": [None, days[253], days[253], None, None],
            "end_date": [days[252], None, None, None, None],
            "line": ["regular"] * 5,
        }
    )

    def held(d):
        return {"1": "Z" if d < 253 else "A", "3": "B", "4": "C"} | ({"2": "Z"} if d >= 253 else {})

    trades = {
        (i, k): rng.randrange(1, 21)
        for i in range(len(days))
        for k in held(i)
        if rng.random() < 0.7
    }
    trades[0, "1"] = 5000
    bars = pl.DataFrame(
        [(days[i], held(i)[k], v) for (i, k), v in trades.items()],
        schema=["trade_date", "symbol", "volume"],
        orient="row",
    ).with_columns(close=pl.lit(2.0))
    expected = []
    for i, day in enumerate(days):
        scores = []
        for k, symbol in held(i).items():
            amounts = [trades[j, k] * 2 for j in range(max(0, i - 21), i) if (j, k) in trades]
            if amounts:
                scores.append((-sum(amounts), symbol))
        expected.extend((day, s) for _, s in sorted(scores)[:2])
    for first in [0, 22, 253]:
        assert _liquidity_results(days, history, bars, days[first], days[-1], 21, 2) == sorted(
            (d, s) for d, s in expected if d >= days[first]
        )


def test_market_cap_rebases_disclosed_shares_through_the_previous_close(lake, monkeypatch):
    from usequity.query import universe

    monkeypatch.setattr(universe, "CAP_COUNT", 1)
    monkeypatch.setattr(sql, "CAP_COUNT", 1)

    def winners(start=None, end=None):
        loaded, made = _kept(lake, "market_cap", start, end)
        assert made.equals(loaded)
        return loaded["symbol"].to_list()

    def change(symbol, day, ratio, flags=()):
        with lake.write() as write:
            write.put(
                "adj_factors",
                pl.DataFrame(
                    {
                        "symbol": [symbol],
                        "ex_date": [day],
                        "share_factor": [ratio],
                        "price_factor": [ratio],
                        "dividend_factor": [1.0],
                        "flags": [list(flags)],
                    },
                    schema_overrides={"flags": pl.List(pl.String)},
                ),
            )
            write.commit()

    assert winners() == ["BBB", "BBX", "AAA"]
    # An unverified amendment does not outrank a count with known acceptance.
    unknown = lake.load("shares_outstanding").filter(pl.col("security_id") == "S1")
    with lake.write() as write:
        write.put(
            "shares_outstanding",
            unknown.with_columns(
                accession=pl.lit("missing-time"),
                accepted_at=pl.lit(None, dtype=pl.Datetime("us", "UTC")),
                filed=pl.lit(D1),
                shares=pl.lit(1e9),
            ),
        )
        write.commit()
    assert winners() == ["BBB", "BBX", "AAA"]
    # BBB consolidates before becoming BBX. D2 still ranks by the D1 close.
    change("BBB", D2, 10.0)
    assert winners() == ["BBB", "AAA", "AAA"]
    assert winners(D3, D3) == ["AAA"]
    # An inferred event cannot determine the historical pool.
    change("BBB", D2, 10.0, ["split_inferred"])
    assert winners() == ["BBB", "BBX", "AAA"]
    # A forward split during the gap between the count and its filing also counts.
    change("AAA", date(2023, 10, 5), 0.1)
    assert winners() == ["BBB", "BBX", "AAA"]  # no AAA interval in October
    change("AAA", D2, 0.1)
    assert winners() == ["BBB", "AAA", "AAA"]
    # A new count already stated on the split date is in the new units.
    newer = (
        lake.load("shares_outstanding")
        .filter(pl.col("accession") == "a")
        .with_columns(
            accession=pl.lit("later"),
            as_of_date=pl.lit(D2),
            filed=pl.lit(D2),
            accepted_at=pl.lit(datetime(2024, 1, 3, 21, tzinfo=UTC)),
            shares=pl.lit(100.0),
        )
    )
    with lake.write() as write:
        write.put("shares_outstanding", newer)
        write.commit()
    assert winners() == ["BBB", "BBX", "AAA"]
    with lake.write() as write:
        write.put(
            "shares_outstanding",
            newer.with_columns(accepted_at=pl.lit(datetime(2024, 1, 4, 16, tzinfo=UTC))),
        )
        write.commit()
    assert winners() == ["BBB", "AAA", "AAA"]


def test_market_cap_compounds_changes_across_rename_without_passing_them_to_a_new_owner():
    import duckdb

    from usequity.query.universe import members

    days = [D1, D2, D3, D4]
    securities = pl.DataFrame({"security_id": ["A", "B"], "asset_type": ["CS", "CS"]})
    history = pl.DataFrame(
        {
            "symbol": ["OLD", "NEW", "OLD"],
            "security_id": ["A", "A", "B"],
            "start_date": [D1, D2, D2],
            "end_date": [D1, None, None],
            "line": ["regular"] * 3,
        }
    )
    bars = pl.DataFrame(
        {
            "symbol": ["OLD", "NEW", "OLD", "NEW", "OLD"],
            "trade_date": [D1, D2, D2, D3, D3],
            "close": [1.0, 1.0, 1.0, 1.0, 1.0],
        }
    )
    shares = pl.DataFrame(
        {
            "security_id": ["A", "B"],
            "filed": [D2, D1],
            "as_of_date": [date(2023, 12, 31)] * 2,
            "shares": [100.0, 160.0],
            "accepted_at": [
                datetime(2024, 1, 3, 21, tzinfo=UTC),
                datetime(2024, 1, 2, 21, tzinfo=UTC),
            ],
            "accession": ["a", "b"],
            "share_class": ["a", "b"],
        }
    )
    factors = pl.DataFrame(
        {
            "symbol": ["OLD", "NEW", "NEW"],
            "ex_date": [D1, D2, D3],
            "share_factor": [0.25, 2.0, 2.0],
            "flags": [[], ["split_redated"], []],
        }
    )
    expected = [("NEW", D3, D3), ("OLD", D4, D4)]
    # A's 100 becomes 200, then 100. B's 160 never changes.
    calculated = members(
        "market_cap",
        securities,
        history,
        D3,
        D4,
        bars=bars,
        sessions=days,
        shares=shares,
        factors=factors,
        count=1,
    )
    assert calculated.rows() == expected
    with duckdb.connect() as con:
        con.register("trading_calendar", pl.DataFrame({"trade_date": days}))
        con.register("securities", securities)
        con.register("_universe_identity", history)
        con.register("daily_bars", bars)
        con.register(
            "shares_outstanding",
            shares.with_columns(
                shares_per_security=pl.lit(1.0), flags=pl.lit([], dtype=pl.List(pl.String))
            ),
        )
        con.register("adj_factors", factors)
        con.execute(sql._cap_macro(1))
        assert (
            con.execute(
                f"SELECT * FROM market_cap_members('{D3}','{D4}') ORDER BY entity"
            ).fetchall()
            == expected
        )
