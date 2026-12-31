"""Regression tests for IFRS fundamentals and expanded US GAAP revenue concepts."""

from __future__ import annotations

from datetime import UTC, date, datetime

import polars as pl
import pytest

from usequity import REGISTRY, USLake
from usequity.datasets.fundamentals.derive import derive
from usequity.maintenance import repair
from usequity.query import sql


def _fact(
    cik: str, taxonomy: str, concept: str, value: float, *, unit: str = "USD", days: int = 365
) -> dict:
    start = date(2024, 1, 1) if days > 0 else None
    end = date(2024, 12, 31)
    return {
        "cik": cik,
        "taxonomy": taxonomy,
        "concept": concept,
        "unit": unit,
        "period_start": start,
        "period_end": end,
        "days": days,
        "value": value,
        "accession": f"{cik}-25-000001",
        "filed": date(2025, 3, 1),
        "form": "10-K" if taxonomy == "us-gaap" else "20-F",
        "fiscal_year": 2024,
        "fiscal_period": "FY",
        "frame": None,
        "source": "sec",
    }


def _filing(cik: str, form: str) -> dict:
    return {
        "cik": cik,
        "accession": f"{cik}-25-000001",
        "form": form,
        "filed": date(2025, 3, 1),
        "accepted_at": datetime(2025, 3, 1, 15, 0, tzinfo=UTC),
        "report_date": date(2024, 12, 31),
        "items": None,
        "primary_document": "doc.htm",
        "is_xbrl": True,
        "is_inline_xbrl": True,
        "size": 1000,
        "source": "sec",
    }


def test_us_gaap_expanded_revenue_concepts_and_ifrs_full_support():
    facts = pl.DataFrame(
        [
            # US GAAP with assessed tax revenue & bank interest income
            _fact(
                "0000000001",
                "us-gaap",
                "RevenueFromContractWithCustomerIncludingAssessedTax",
                500.0,
            ),
            _fact("0000000002", "us-gaap", "InterestAndDividendIncomeOperating", 300.0),
            # A minority interest of unknown share keeps ProfitLoss out of net_income
            _fact("0000000002", "us-gaap", "ProfitLoss", 80.0),
            _fact("0000000002", "us-gaap", "MinorityInterest", 10.0, days=0),
            # IFRS filer (e.g. TSM / ASML / NVO)
            _fact("0000000003", "ifrs-full", "Revenue", 1000.0),
            _fact("0000000003", "ifrs-full", "ProfitLossAttributableToOwnersOfParent", 250.0),
            _fact("0000000003", "ifrs-full", "ProfitLoss", 260.0),
            _fact("0000000003", "ifrs-full", "EquityAttributableToOwnersOfParent", 1200.0, days=0),
            _fact("0000000003", "ifrs-full", "Assets", 2400.0, days=0),
            _fact("0000000003", "ifrs-full", "Liabilities", 1200.0, days=0),
        ]
    )
    out = derive(facts)
    got = {(r["cik"], r["item"]): r["value"] for r in out.iter_rows(named=True)}

    assert got[("0000000001", "revenue")] == 500.0
    assert got[("0000000002", "revenue")] == 300.0
    assert ("0000000002", "net_income") not in got
    assert got[("0000000002", "profit_including_minority")] == 80.0

    # IFRS filer gets revenue, net_income (prefers owners of parent over total ProfitLoss), equity, assets, liabilities
    assert got[("0000000003", "revenue")] == 1000.0
    assert got[("0000000003", "net_income")] == 250.0
    assert got[("0000000003", "equity")] == 1200.0
    assert got[("0000000003", "assets")] == 2400.0
    assert got[("0000000003", "liabilities")] == 1200.0


TOTAL = "NetIncomeLossAttributableToNoncontrollingInterest"
REDEEMABLE = "NetIncomeLossAttributableToRedeemableNoncontrollingInterest"
OTHER = "NetIncomeLossAttributableToNonredeemableNoncontrollingInterest"
COMMON = "NetIncomeLossAvailableToCommonStockholdersBasic"


@pytest.mark.parametrize(
    "facts, expected",
    [
        ({}, 100.0),
        ({TOTAL: 15.0}, 85.0),
        ({TOTAL: -5.0, COMMON: 105.0}, 105.0),
        ({REDEEMABLE: 4.0, OTHER: 6.0}, 90.0),
        ({TOTAL: 0.0, COMMON: 90.0}, 100.0),
        # One part of the share, or a share the income to common contradicts, settles nothing.
        ({REDEEMABLE: 4.0}, None),
        ({TOTAL: 15.0, COMMON: 100.0}, None),
        # A filing that states net income is left alone.
        ({TOTAL: 15.0, "NetIncomeLoss": 84.0}, 84.0),
    ],
)
def test_net_income_from_profit_less_the_minority_share(tmp_path, facts, expected):
    rows = pl.DataFrame(
        [
            _fact("0000000001", "us-gaap", concept, value)
            for concept, value in {"ProfitLoss": 100.0, **facts}.items()
        ]
    ).with_columns(pl.col("frame").cast(pl.String))
    lake = USLake.init(tmp_path, REGISTRY)
    with lake.write("seed") as write:
        write.put(
            "filings",
            pl.DataFrame([_filing("0000000001", "10-K")]).with_columns(
                pl.col("items").cast(pl.String)
            ),
        )
        write.put("financial_facts", rows)
        write.commit()
    assert repair.fundamentals(lake) is not None
    for got in (derive(rows), lake.load("fundamentals", as_of="2025-04-01")):
        values = got.filter(pl.col("item") == "net_income")["value"].to_list()
        assert values == ([] if expected is None else [expected])


def test_ifrs_repair_sql_macro_and_as_of_parity(tmp_path):
    lake = USLake.init(tmp_path, REGISTRY)
    filings = pl.DataFrame(
        [
            _filing("0000000001", "10-K"),
            _filing("0000000003", "20-F"),
        ]
    ).with_columns(pl.col("items").cast(pl.String))
    facts = pl.DataFrame(
        [
            _fact("0000000001", "us-gaap", "Revenues", 500.0),
            _fact("0000000003", "ifrs-full", "Revenue", 1000.0),
            _fact("0000000003", "ifrs-full", "ProfitLossAttributableToOwnersOfParent", 250.0),
            _fact("0000000003", "ifrs-full", "ProfitLoss", 260.0),
            _fact("0000000003", "ifrs-full", "EquityAttributableToOwnersOfParent", 1200.0, days=0),
            _fact("0000000003", "ifrs-full", "Assets", 2400.0, days=0),
            _fact("0000000003", "ifrs-full", "Liabilities", 1200.0, days=0),
        ]
    ).with_columns(pl.col("frame").cast(pl.String))
    with lake.write("seed") as write:
        write.put("filings", filings)
        write.put("financial_facts", facts)
        write.commit()

    # First repair populates both US-GAAP and IFRS fundamentals from financial_facts.
    assert repair.fundamentals(lake) is not None
    # Second repair verifies the anti-join source check accepts existing IFRS rows and is idempotent.
    assert repair.fundamentals(lake) is None

    stored = lake.load("fundamentals")
    got = {(r["cik"], r["item"]): r["value"] for r in stored.iter_rows(named=True)}
    assert got[("0000000001", "revenue")] == 500.0
    assert got[("0000000003", "revenue")] == 1000.0
    assert got[("0000000003", "net_income")] == 250.0
    assert got[("0000000003", "equity")] == 1200.0

    # Point-in-time Python load and DuckDB SQL macro return identical IFRS + US-GAAP rows.
    as_of_py = lake.load("fundamentals", as_of="2025-04-01")
    as_of_sql = sql.query(
        lake,
        "SELECT * FROM fundamentals_as_of(DATE '2025-04-01') "
        "ORDER BY cik, item, period_end, filed, days",
    )
    assert as_of_py.equals(as_of_sql)
    assert as_of_py.filter(pl.col("cik") == "0000000003").height == 6
