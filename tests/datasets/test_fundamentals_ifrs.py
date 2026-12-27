"""Regression tests for IFRS fundamentals and expanded US GAAP revenue concepts."""

from __future__ import annotations

from datetime import date

import polars as pl

from usequity.datasets.fundamentals.derive import derive


def _fact(cik: str, taxonomy: str, concept: str, value: float, *, unit: str = "USD", days: int = 365) -> dict:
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
    }


def test_us_gaap_expanded_revenue_concepts_and_ifrs_full_support():
    facts = pl.DataFrame(
        [
            # US GAAP with assessed tax revenue & bank interest income
            _fact("0000000001", "us-gaap", "RevenueFromContractWithCustomerIncludingAssessedTax", 500.0),
            _fact("0000000002", "us-gaap", "InterestAndDividendIncomeOperating", 300.0),
            # US GAAP ProfitLoss must NOT leak into net_income (only profit_including_minority)
            _fact("0000000002", "us-gaap", "ProfitLoss", 80.0),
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
