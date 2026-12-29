"""valuation_metrics: strict PIT acceptance cutoff, split restatement, and multi-class caps."""

from __future__ import annotations

from datetime import UTC, date, datetime

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError

from usequity import REGISTRY, USLake
from usequity.datasets.valuation_metrics import derive
from usequity.health import Report
from usequity.steps import derivations
from usequity.steps.valuation import rederive


def test_derive_enforces_after_hours_pit_cutoff_splits_and_multiclass_issuer_cap():
    d1 = date(2025, 5, 1)  # Filing accepted at 16:05 ET -> NOT visible on d1 close!
    d2 = date(2025, 5, 2)  # Filing IS visible on d2 close
    d3 = date(2025, 5, 5)  # 2-for-1 split on d3 (share_factor=0.5, close halves)

    securities = pl.DataFrame(
        {
            "security_id": ["s-a", "s-c"],
            "cik": ["0000000001", "0000000001"],
            "asset_type": ["CS", "CS"],
        }
    )
    history = pl.DataFrame(
        [
            {
                "symbol": "GOOGL",
                "security_id": "s-a",
                "start_date": d1,
                "end_date": None,
                "line": "regular",
            },
            {
                "symbol": "GOOG",
                "security_id": "s-c",
                "start_date": d1,
                "end_date": None,
                "line": "regular",
            },
        ],
        schema_overrides={"start_date": pl.Date, "end_date": pl.Date},
    )
    bars = pl.DataFrame(
        [
            {"trade_date": d1, "symbol": "GOOGL", "close": 100.0},
            {"trade_date": d2, "symbol": "GOOGL", "close": 100.0},
            {"trade_date": d3, "symbol": "GOOGL", "close": 50.0},
            {"trade_date": d1, "symbol": "GOOG", "close": 100.0},
            {"trade_date": d2, "symbol": "GOOG", "close": 100.0},
            {"trade_date": d3, "symbol": "GOOG", "close": 50.0},
        ]
    )
    adj_factors = pl.DataFrame(
        [
            {"ex_date": d3, "symbol": "GOOGL", "share_factor": 0.5, "flags": []},
            {"ex_date": d3, "symbol": "GOOG", "share_factor": 0.5, "flags": []},
        ],
        schema_overrides={"flags": pl.List(pl.String)},
    )
    # 16:05 America/New_York on 2025-05-01 (EDT = UTC-4) is 20:05 UTC!
    after_close_utc = datetime(2025, 5, 1, 20, 5, 0, tzinfo=UTC)
    shares_outstanding = pl.DataFrame(
        [
            {
                "cik": "0000000001",
                "accession": "acc-1",
                "filed": d1,
                "accepted_at": after_close_utc,
                "share_class": "ClassA",
                "as_of_date": date(2025, 4, 20),
                "shares": 60.0,
                "security_id": "s-a",
                "flags": [],
            },
            {
                "cik": "0000000001",
                "accession": "acc-1",
                "filed": d1,
                "accepted_at": after_close_utc,
                "share_class": "ClassC",
                "as_of_date": date(2025, 4, 20),
                "shares": 30.0,
                "security_id": "s-c",
                "flags": [],
            },
            {
                "cik": "0000000001",
                "accession": "acc-1",
                "filed": d1,
                "accepted_at": after_close_utc,
                "share_class": "ClassB",
                "as_of_date": date(2025, 4, 20),
                "shares": 10.0,
                "security_id": None,
                "flags": ["class_not_mapped"],
            },
        ],
        schema_overrides={"flags": pl.List(pl.String)},
    )
    filings = pl.DataFrame(
        {
            "cik": ["0000000001"],
            "accession": ["acc-1"],
            "accepted_at": [after_close_utc],
        }
    )
    # Four contiguous quarters of net_income (sum = 500) + revenue (sum = 2000) + instant equity = 2500.
    fundamentals = pl.DataFrame(
        [
            {
                "cik": "0000000001",
                "accession": "acc-1",
                "item": "net_income",
                "period_type": "quarter",
                "period": "2024-06",
                "period_end": date(2024, 6, 30),
                "filed": d1,
                "value": 100.0,
                "unit": "USD",
            },
            {
                "cik": "0000000001",
                "accession": "acc-1",
                "item": "net_income",
                "period_type": "quarter",
                "period": "2024-09",
                "period_end": date(2024, 9, 30),
                "filed": d1,
                "value": 120.0,
                "unit": "USD",
            },
            {
                "cik": "0000000001",
                "accession": "acc-1",
                "item": "net_income",
                "period_type": "quarter",
                "period": "2024-12",
                "period_end": date(2024, 12, 31),
                "filed": d1,
                "value": 130.0,
                "unit": "USD",
            },
            {
                "cik": "0000000001",
                "accession": "acc-1",
                "item": "net_income",
                "period_type": "quarter",
                "period": "2025-03",
                "period_end": date(2025, 3, 31),
                "filed": d1,
                "value": 150.0,
                "unit": "USD",
            },
            {
                "cik": "0000000001",
                "accession": "acc-1",
                "item": "revenue",
                "period_type": "year",
                "period": "2024-12",
                "period_end": date(2024, 12, 31),
                "filed": d1,
                "value": 2000.0,
                "unit": "USD",
            },
            {
                "cik": "0000000001",
                "accession": "acc-1",
                "item": "equity",
                "period_type": "instant",
                "period": "2025-03",
                "period_end": date(2025, 3, 31),
                "filed": d1,
                "value": 2500.0,
                "unit": "USD",
            },
        ]
    )

    out = derive(bars, adj_factors, securities, history, shares_outstanding, fundamentals, filings)

    # d1 MUST NOT appear because acc-1 was accepted after 16:00 ET on d1!
    assert d1 not in set(out["trade_date"])

    # On d2: GOOGL class cap = 60*100 = 6000, GOOG class cap = 30*100 = 3000,
    # unlisted Class B = 10*100 = 1000 -> issuer_market_cap = 10,000!
    r2 = out.filter((pl.col("trade_date") == d2) & (pl.col("symbol") == "GOOGL")).to_dicts()[0]
    assert r2["shares_pit"] == pytest.approx(60.0)
    assert r2["market_cap"] == pytest.approx(6000.0)
    assert r2["issuer_market_cap"] == pytest.approx(10_000.0)
    assert r2["net_income_ttm"] == pytest.approx(500.0)
    assert r2["revenue_ttm"] == pytest.approx(2000.0)
    assert r2["equity_pit"] == pytest.approx(2500.0)
    assert r2["pe_ttm"] == pytest.approx(20.0)
    assert r2["pb"] == pytest.approx(4.0)
    assert r2["ps_ttm"] == pytest.approx(5.0)

    # On d3 after 2:1 split (close halves to 50): shares_pit doubles to 120, caps & ratios stay invariant!
    r3 = out.filter((pl.col("trade_date") == d3) & (pl.col("symbol") == "GOOGL")).to_dicts()[0]
    assert r3["shares_pit"] == pytest.approx(120.0)
    assert r3["market_cap"] == pytest.approx(6000.0)
    assert r3["issuer_market_cap"] == pytest.approx(10_000.0)
    assert r3["pe_ttm"] == pytest.approx(20.0)
    assert r3["pb"] == pytest.approx(4.0)
    assert r3["ps_ttm"] == pytest.approx(5.0)

    # A filing date cannot stand in for the time EDGAR accepted a disclosure.
    missing = filings.with_columns(accepted_at=pl.lit(None, dtype=pl.Datetime("us", "UTC")))
    no_facts = derive(
        bars, adj_factors, securities, history, shares_outstanding, fundamentals, missing
    )
    assert no_facts.height == out.height
    for column in ("net_income_ttm", "revenue_ttm", "equity_pit", "pe_ttm"):
        assert no_facts[column].null_count() == no_facts.height
    no_counts = shares_outstanding.with_columns(accepted_at=pl.lit(None))
    no_caps = derive(bars, adj_factors, securities, history, no_counts, fundamentals, filings)
    assert no_caps.height == out.height
    assert no_caps["issuer_market_cap"].null_count() == no_caps.height


@pytest.fixture
def lake(tmp_path):
    try:
        return USLake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))


@pytest.mark.parametrize("d2", [date(2025, 5, 5), date(2025, 6, 2)])
def test_rederive_valuation_metrics_resolves_renames_on_read(lake, d2):
    d1 = date(2025, 5, 2)
    acc_time = datetime(2025, 5, 2, 13, 0, 0, tzinfo=UTC)  # 09:00 EDT (before 16:00 close)
    with lake.write("seed") as write:
        write.put(
            "securities",
            pl.DataFrame(
                {
                    "security_id": ["s-meta"],
                    "symbol": ["META"],
                    "name": ["Meta"],
                    "asset_type": ["CS"],
                    "exchange": ["XNAS"],
                    "cik": ["0001326801"],
                    "figi": [None],
                    "share_class_figi": [None],
                    "delist_date": [None],
                    "source": ["massive"],
                    "cik_check": [None],
                    "vendor_cik": [None],
                },
                schema_overrides={"delist_date": pl.Date},
            ),
        )
        write.put(
            "security_attributes",
            pl.DataFrame(
                [
                    {
                        "symbol": "FB",
                        "start_date": d1,
                        "end_date": d1,
                        "security_id": "s-meta",
                        "name": "Facebook",
                        "asset_type": "CS",
                        "basis": "directory",
                        "start_basis": "stated",
                        "status": "listed",
                        "line": "regular",
                    },
                    {
                        "symbol": "META",
                        "start_date": d2,
                        "end_date": None,
                        "security_id": "s-meta",
                        "name": "Meta",
                        "asset_type": "CS",
                        "basis": "directory",
                        "start_basis": "stated",
                        "status": "listed",
                        "line": "regular",
                    },
                ],
                schema_overrides={"start_date": pl.Date, "end_date": pl.Date},
            ),
        )
        write.put(
            "daily_bars",
            pl.DataFrame(
                [
                    {
                        "trade_date": d1,
                        "symbol": "FB",
                        "open": 100.0,
                        "high": 101.0,
                        "low": 99.0,
                        "close": 100.0,
                        "volume": 1000.0,
                        "vwap": 100.0,
                        "trades": 10,
                        "source": "massive",
                        "flags": [],
                    },
                    {
                        "trade_date": d2,
                        "symbol": "META",
                        "open": 105.0,
                        "high": 106.0,
                        "low": 104.0,
                        "close": 105.0,
                        "volume": 1000.0,
                        "vwap": 105.0,
                        "trades": 10,
                        "source": "massive",
                        "flags": [],
                    },
                ],
                schema_overrides={"flags": pl.List(pl.String)},
            ),
        )
        write.put(
            "shares_outstanding",
            pl.DataFrame(
                [
                    {
                        "cik": "0001326801",
                        "accession": "0001326801-25-000001",
                        "form": "10-Q",
                        "filed": d1,
                        "accepted_at": acc_time,
                        "share_class": "ClassA",
                        "as_of_date": date(2025, 4, 25),
                        "shares": 100.0,
                        "security_id": "s-meta",
                        "symbol": "FB",
                        "basis": "cover_symbol",
                        "source": "sec_notes",
                        "flags": [],
                    }
                ],
                schema_overrides={"flags": pl.List(pl.String)},
            ),
        )
        write.commit()

    assert "valuation_metrics" in derivations.pending(lake)
    report = Report()
    rederive(lake, report)
    assert len(report.commits) == 1
    assert "valuation_metrics" not in derivations.pending(lake)

    # Reading by current ticker META returns BOTH FB (d1) and META (d2) with security_id attached!
    loaded = lake.load("valuation_metrics", symbols=["META"], universe="listed_common").sort(
        "trade_date"
    )
    assert loaded["symbol"].to_list() == ["FB", "META"]
    assert loaded["security_id"].to_list() == ["s-meta", "s-meta"]
    assert loaded["market_cap"].to_list() == pytest.approx([10_000.0, 10_500.0])

    # Second rederive is a clean no-op.
    report2 = Report()
    rederive(lake, report2)
    assert report2.commits == []

    # Removing a session or an entire month must remove the corresponding
    # valuation without losing an earlier unchanged month.
    from equitylake_core.lake import Lake

    bars = Lake.load(lake, "daily_bars").filter(pl.col("trade_date") == d1)
    with lake.write("remove-last-session") as write:
        write.replace("daily_bars", bars)
        write.commit()
    rederive(lake, report2)
    assert len(report2.commits) == 1
    assert Lake.load(lake, "valuation_metrics")["trade_date"].to_list() == [d1]


def test_rederive_preserves_original_pit_vintage_when_comparative_filing_exists(lake):
    """A later 2026 comparative 10-K must not erase the original 2025 filing vintage."""
    d_2025 = date(2025, 11, 3)
    d_2026 = date(2026, 11, 5)
    with lake.write("seed") as write:
        write.put(
            "securities",
            pl.DataFrame(
                {
                    "security_id": ["s-aapl"],
                    "symbol": ["AAPL"],
                    "name": ["Apple"],
                    "asset_type": ["CS"],
                    "exchange": ["XNAS"],
                    "cik": ["0000320193"],
                    "figi": [None],
                    "share_class_figi": [None],
                    "delist_date": [None],
                    "source": ["massive"],
                    "cik_check": [None],
                    "vendor_cik": [None],
                },
                schema_overrides={"delist_date": pl.Date},
            ),
        )
        write.put(
            "security_attributes",
            pl.DataFrame(
                [
                    {
                        "symbol": "AAPL",
                        "start_date": date(2025, 1, 1),
                        "end_date": None,
                        "security_id": "s-aapl",
                        "name": "Apple",
                        "asset_type": "CS",
                        "basis": "directory",
                        "start_basis": "stated",
                        "status": "listed",
                        "line": "regular",
                    },
                ],
                schema_overrides={"start_date": pl.Date, "end_date": pl.Date},
            ),
        )
        write.put(
            "daily_bars",
            pl.DataFrame(
                [
                    {
                        "trade_date": d_2025,
                        "symbol": "AAPL",
                        "open": 200.0,
                        "high": 201.0,
                        "low": 199.0,
                        "close": 200.0,
                        "volume": 1000.0,
                        "vwap": 200.0,
                        "trades": 10,
                        "source": "massive",
                        "flags": [],
                    },
                    {
                        "trade_date": d_2026,
                        "symbol": "AAPL",
                        "open": 250.0,
                        "high": 251.0,
                        "low": 249.0,
                        "close": 250.0,
                        "volume": 1000.0,
                        "vwap": 250.0,
                        "trades": 10,
                        "source": "massive",
                        "flags": [],
                    },
                ],
                schema_overrides={"flags": pl.List(pl.String)},
            ),
        )
        write.put(
            "filings",
            pl.DataFrame(
                [
                    {
                        "cik": "0000320193",
                        "accession": "acc-2025",
                        "form": "10-K",
                        "filed": date(2025, 10, 31),
                        "accepted_at": datetime(2025, 10, 31, 14, 0, tzinfo=UTC),
                        "report_date": date(2025, 9, 27),
                        "primary_document": "a.htm",
                        "source": "sec",
                    },
                    {
                        "cik": "0000320193",
                        "accession": "acc-2026",
                        "form": "10-K",
                        "filed": date(2026, 11, 3),
                        "accepted_at": datetime(2026, 11, 3, 14, 0, tzinfo=UTC),
                        "report_date": date(2026, 9, 26),
                        "primary_document": "b.htm",
                        "source": "sec",
                    },
                ]
            ),
        )
        write.put(
            "shares_outstanding",
            pl.DataFrame(
                [
                    {
                        "cik": "0000320193",
                        "accession": "acc-2025",
                        "form": "10-K",
                        "filed": date(2025, 10, 31),
                        "accepted_at": datetime(2025, 10, 31, 14, 0, tzinfo=UTC),
                        "share_class": "",
                        "as_of_date": date(2025, 10, 15),
                        "shares": 100.0,
                        "security_id": "s-aapl",
                        "symbol": "AAPL",
                        "basis": "common_class",
                        "source": "sec_notes",
                        "flags": [],
                    },
                    {
                        "cik": "0000320193",
                        "accession": "acc-2026",
                        "form": "10-K",
                        "filed": date(2026, 11, 3),
                        "accepted_at": datetime(2026, 11, 3, 14, 0, tzinfo=UTC),
                        "share_class": "",
                        "as_of_date": date(2026, 10, 15),
                        "shares": 100.0,
                        "security_id": "s-aapl",
                        "symbol": "AAPL",
                        "basis": "common_class",
                        "source": "sec_notes",
                        "flags": [],
                    },
                ],
                schema_overrides={"flags": pl.List(pl.String)},
            ),
        )
        write.put(
            "fundamentals",
            pl.DataFrame(
                [
                    # Original FY2025 10-K vintage (net_income = 1000)
                    {
                        "cik": "0000320193",
                        "item": "net_income",
                        "period_start": date(2024, 9, 29),
                        "period_end": date(2025, 9, 27),
                        "days": 364,
                        "period_type": "year",
                        "period": "2025-09",
                        "value": 1000.0,
                        "unit": "USD",
                        "concept": "NetIncomeLoss",
                        "accession": "acc-2025",
                        "filed": date(2025, 10, 31),
                        "form": "10-K",
                        "fiscal_year": 2025,
                        "fiscal_period": "FY",
                        "derived": False,
                    },
                    # Comparative FY2025 repeated in FY2026 10-K (restated to 1050) + FY2026 (1250)
                    {
                        "cik": "0000320193",
                        "item": "net_income",
                        "period_start": date(2024, 9, 29),
                        "period_end": date(2025, 9, 27),
                        "days": 364,
                        "period_type": "year",
                        "period": "2025-09",
                        "value": 1050.0,
                        "unit": "USD",
                        "concept": "NetIncomeLoss",
                        "accession": "acc-2026",
                        "filed": date(2026, 11, 3),
                        "form": "10-K",
                        "fiscal_year": 2026,
                        "fiscal_period": "FY",
                        "derived": False,
                    },
                    {
                        "cik": "0000320193",
                        "item": "net_income",
                        "period_start": date(2025, 9, 28),
                        "period_end": date(2026, 9, 26),
                        "days": 364,
                        "period_type": "year",
                        "period": "2026-09",
                        "value": 1250.0,
                        "unit": "USD",
                        "concept": "NetIncomeLoss",
                        "accession": "acc-2026",
                        "filed": date(2026, 11, 3),
                        "form": "10-K",
                        "fiscal_year": 2026,
                        "fiscal_period": "FY",
                        "derived": False,
                    },
                ]
            ),
        )
        write.commit()

    rederive(lake, Report())
    loaded = lake.load("valuation_metrics").sort("trade_date")
    assert loaded.height == 2
    # On 2025-11-03: sees ORIGINAL FY2025 vintage (1000 -> PE = 20000/1000 = 20.0), NOT the 2026 restatement!
    assert loaded["net_income_ttm"][0] == pytest.approx(1000.0)
    assert loaded["pe_ttm"][0] == pytest.approx(20.0)
    # On 2026-11-05: sees FY2026 (1250 -> PE = 25000/1250 = 20.0).
    assert loaded["net_income_ttm"][1] == pytest.approx(1250.0)
    assert loaded["pe_ttm"][1] == pytest.approx(20.0)
