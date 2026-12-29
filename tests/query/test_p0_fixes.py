"""Historical reads, universe membership and valuation cutoffs."""

from __future__ import annotations

from datetime import UTC, date, datetime

import polars as pl
import pytest
from equitylake_core.catalog import CatalogError

from usequity.datasets.valuation_metrics.derive import derive as derive_valuation
from usequity.market import REGISTRY
from usequity.query.lake import USLake
from usequity.query.universe import LIQUID_COMMON, spans


def test_valuation_sorts_by_accepted_at_before_accession():
    bars = pl.DataFrame({"trade_date": [date(2024, 3, 5)], "symbol": ["AAA"], "close": [10.0]})
    adj = pl.DataFrame(
        schema={
            "ex_date": pl.Date,
            "symbol": pl.String,
            "share_factor": pl.Float64,
            "flags": pl.List(pl.String),
        }
    )
    secs = pl.DataFrame({"security_id": ["S1"], "cik": ["0000000001"], "asset_type": ["CS"]})
    hist = pl.DataFrame(
        {
            "symbol": ["AAA"],
            "security_id": ["S1"],
            "start_date": [date(2020, 1, 1)],
            "end_date": [None],
            "line": [None],
        },
        schema_overrides={"end_date": pl.Date, "line": pl.String},
    )
    shares = pl.DataFrame(
        {
            "cik": ["0000000001"],
            "accession": ["0000000001-24-000001"],
            "filed": [date(2024, 3, 1)],
            "accepted_at": [datetime(2024, 3, 1, 14, 0, tzinfo=UTC)],
            "share_class": ["Common"],
            "as_of_date": [date(2024, 2, 20)],
            "shares": [100.0],
            "shares_per_security": [1.0],
            "security_id": ["S1"],
            "flags": [[]],
        },
        schema_overrides={"flags": pl.List(pl.String)},
    )
    # Earlier original filing has lexicographically LARGER accession (9999...) than later amendment (0001...).
    filings = pl.DataFrame(
        {
            "cik": ["0000000001", "0000000001"],
            "accession": ["9999999999-24-000001", "0000000001-24-000002"],
            "accepted_at": [
                datetime(2024, 3, 1, 14, 0, tzinfo=UTC),  # 09:00 ET -> known 2024-03-01
                datetime(2024, 3, 1, 18, 0, tzinfo=UTC),  # 13:00 ET -> known 2024-03-01 (later!)
            ],
        }
    )
    fundamentals = pl.DataFrame(
        {
            "cik": ["0000000001", "0000000001"],
            "accession": ["9999999999-24-000001", "0000000001-24-000002"],
            "item": ["equity", "equity"],
            "period_type": ["instant", "instant"],
            "period": ["2023-12", "2023-12"],
            "period_end": [date(2023, 12, 31), date(2023, 12, 31)],
            "filed": [date(2024, 3, 1), date(2024, 3, 1)],
            "value": [100.0, 250.0],
            "unit": ["USD", "USD"],
        }
    )
    out = derive_valuation(bars, adj, secs, hist, shares, fundamentals, filings)
    assert out["equity_pit"].to_list() == pytest.approx([250.0])


def test_valuation_clears_retired_unlisted_shares_and_respects_early_close():
    bars = pl.DataFrame(
        {
            "trade_date": [date(2024, 3, 5), date(2024, 7, 3), date(2024, 7, 5)],
            "symbol": ["AAA", "AAA", "AAA"],
            "close": [10.0, 10.0, 10.0],
        }
    )
    adj = pl.DataFrame(
        schema={
            "ex_date": pl.Date,
            "symbol": pl.String,
            "share_factor": pl.Float64,
            "flags": pl.List(pl.String),
        }
    )
    secs = pl.DataFrame({"security_id": ["S1"], "cik": ["0000000001"], "asset_type": ["CS"]})
    hist = pl.DataFrame(
        {
            "symbol": ["AAA"],
            "security_id": ["S1"],
            "start_date": [date(2020, 1, 1)],
            "end_date": [None],
            "line": [None],
        },
        schema_overrides={"end_date": pl.Date, "line": pl.String},
    )
    # Q1: 100 listed Class A + 50 unlisted Class B.
    # On July 3 (early close 13:00 ET = 17:00 UTC), issuer files at 14:00 ET (18:00 UTC)
    # after converting all Class B to Class A (now 150 listed, 0 unlisted).
    shares = pl.DataFrame(
        {
            "cik": ["0000000001", "0000000001", "0000000001"],
            "accession": ["acc-1", "acc-1", "acc-2"],
            "filed": [date(2024, 3, 1), date(2024, 3, 1), date(2024, 7, 3)],
            "accepted_at": [
                datetime(2024, 3, 1, 14, 0, tzinfo=UTC),
                datetime(2024, 3, 1, 14, 0, tzinfo=UTC),
                datetime(2024, 7, 3, 18, 0, tzinfo=UTC),  # 14:00 ET > 13:00 ET early close!
            ],
            "share_class": ["Class A", "Class B", "Class A"],
            "as_of_date": [date(2024, 2, 20), date(2024, 2, 20), date(2024, 6, 30)],
            "shares": [100.0, 50.0, 150.0],
            "shares_per_security": [1.0, 1.0, 1.0],
            "security_id": ["S1", None, "S1"],
            "flags": [[], ["class_not_mapped"], []],
        },
        schema_overrides={"flags": pl.List(pl.String)},
    )
    calendar = pl.DataFrame(
        {
            "trade_date": [date(2024, 3, 5), date(2024, 7, 3), date(2024, 7, 5)],
            "close_at": [
                datetime(2024, 3, 5, 21, 0, tzinfo=UTC),
                datetime(2024, 7, 3, 17, 0, tzinfo=UTC),  # 13:00 ET early close
                datetime(2024, 7, 5, 20, 0, tzinfo=UTC),
            ],
        }
    )
    empty_fund = pl.DataFrame(
        schema={
            "cik": pl.String,
            "accession": pl.String,
            "item": pl.String,
            "period_type": pl.String,
            "period": pl.String,
            "period_end": pl.Date,
            "filed": pl.Date,
            "value": pl.Float64,
            "unit": pl.String,
        }
    )
    empty_filings = pl.DataFrame(
        schema={"cik": pl.String, "accession": pl.String, "accepted_at": pl.Datetime("us", "UTC")}
    )
    out = derive_valuation(
        bars, adj, secs, hist, shares, empty_fund, empty_filings, calendar=calendar
    ).sort("trade_date")
    # 2024-03-05: 100 listed + 50 unlisted = 1500
    # 2024-07-03: filing at 14:00 ET arrived AFTER 13:00 ET early close -> still 100 listed + 50 unlisted = 1500 (not leaked!)
    # 2024-07-05: filing visible -> 150 listed + 0 unlisted = 1500 (not 2000 double-counted!)
    assert out["market_cap"].to_list() == pytest.approx([1000.0, 1000.0, 1500.0])
    assert out["issuer_market_cap"].to_list() == pytest.approx([1500.0, 1500.0, 1500.0])


def test_liquid_common_excludes_etfs():
    secs = pl.DataFrame({"security_id": ["S_ETF", "S_CS"], "asset_type": ["ETF", "CS"]})
    hist = pl.DataFrame(
        {
            "symbol": ["SPY", "AAPL"],
            "security_id": ["S_ETF", "S_CS"],
            "start_date": [date(2020, 1, 1), date(2020, 1, 1)],
            "end_date": [None, None],
            "line": [None, None],
        },
        schema_overrides={"end_date": pl.Date, "line": pl.String},
    )
    bars = pl.DataFrame(
        {
            "trade_date": [date(2024, 1, 2), date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 3)],
            "symbol": ["SPY", "AAPL", "SPY", "AAPL"],
            "close": [500.0, 100.0, 500.0, 100.0],
            "volume": [1_000_000.0, 10_000.0, 1_000_000.0, 10_000.0],
        }
    )
    out = spans(
        LIQUID_COMMON,
        secs,
        hist,
        bars=bars,
        sessions=[date(2024, 1, 2), date(2024, 1, 3)],
        trailing=1,
        count=1,
    )
    assert out["symbol"].to_list() == ["AAPL"]


def test_us_lake_fail_loud_as_of_columns_security_id_and_clipped_universe_members(tmp_path):
    lake = USLake.init(tmp_path, REGISTRY)
    with lake.write() as w:
        w.put(
            "securities",
            pl.DataFrame(
                {
                    "security_id": ["S_NEW"],
                    "cik": ["0000000001"],
                    "name": ["Acme"],
                    "asset_type": ["CS"],
                    "type_basis": ["vendor"],
                    "exchange": ["XNAS"],
                    "active": [True],
                    "delist_date": [None],
                    "share_class_figi": [None],
                },
                schema_overrides={
                    "delist_date": pl.Date,
                    "share_class_figi": pl.String,
                },
            ),
        )
        w.put(
            "security_attributes",
            pl.DataFrame(
                {
                    "symbol": ["ACME"],
                    "security_id": ["S_NEW"],
                    "start_date": [date(2020, 1, 1)],
                    "end_date": [None],
                    "exchange": ["XNAS"],
                    "line": [None],
                },
                schema_overrides={"end_date": pl.Date, "line": pl.String},
            ),
        )
        w.put(
            "daily_bars",
            pl.DataFrame(
                {
                    "trade_date": [date(2024, 1, 2)],
                    "symbol": ["ACME"],
                    "open": [10.0],
                    "high": [11.0],
                    "low": [9.5],
                    "close": [10.5],
                    "volume": [1000.0],
                    "vwap": [10.2],
                }
            ),
        )
        w.commit()

    # Fail-loud when as_of is passed without symbols to non-PIT daily_bars.
    with pytest.raises(ValueError, match="declares no availability"):
        lake.load("daily_bars", as_of=date(2024, 1, 2))

    # Passing security_id inside columns= must succeed without duplicates.
    bars = lake.load("daily_bars", columns=["trade_date", "symbol", "security_id"])
    assert bars.columns == ["trade_date", "symbol", "security_id"]
    assert bars["security_id"].to_list() == ["S_NEW"]

    # universe_members clips listed_common to requested [start, end].
    mem = lake.universe_members("listed_common", start=date(2024, 1, 1), end=date(2024, 1, 31))
    assert mem["start_date"].to_list() == [date(2024, 1, 1)]
    assert mem["end_date"].to_list() == [date(2024, 1, 31)]


def test_on_requires_an_interval_even_for_issuer_reads(tmp_path):
    lake = USLake.init(tmp_path, REGISTRY)
    with pytest.raises(ValueError, match="filings declares no interval"):
        lake.load("filings", on="2024-01-02")


def test_security_id_resolution_respects_the_requested_snapshot(tmp_path):
    lake = USLake.init(tmp_path, REGISTRY)
    before = lake.snapshot()
    ids = ["old", "new", "old", "other"]
    assert lake.resolve_security_ids(ids) == ids
    with lake.write() as write:
        write.put(
            "security_aliases",
            pl.DataFrame(
                {
                    "alias": ["old"],
                    "security_id": ["new"],
                    "reason": ["id_rule"],
                    "since": [date(2024, 1, 2)],
                }
            ),
        )
        write.commit()
    assert lake.resolve_security_ids(ids) == ["new", "new", "new", "other"]
    assert lake.resolve_security_ids(ids, snapshot=before) == ids
    with pytest.raises(CatalogError, match="snapshot"):
        lake.resolve_security_ids(ids, snapshot=lake.snapshot() + 1)
