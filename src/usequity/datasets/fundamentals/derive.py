"""Standard items from US GAAP facts, with the quarters filings only report cumulatively.

A pure function of ``financial_facts`` rows: it never asks a source.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import polars as pl

Kind = Literal["flow", "balance", "per_share", "shares"]


@dataclass(frozen=True)
class Item:
    name: str
    kind: Kind
    unit: str
    #: US GAAP concepts that mean this item, preferred first.
    concepts: tuple[str, ...]


ITEMS = (
    Item(
        "revenue",
        "flow",
        "USD",
        (
            "Revenues",
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "RevenueFromContractWithCustomerIncludingAssessedTax",
            "SalesRevenueNet",
            "SalesRevenueGoodsNet",
            "SalesRevenueServicesNet",
        ),
    ),
    Item(
        "cost_of_revenue",
        "flow",
        "USD",
        ("CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold"),
    ),
    Item("gross_profit", "flow", "USD", ("GrossProfit",)),
    Item("operating_income", "flow", "USD", ("OperatingIncomeLoss",)),
    Item(
        "pretax_income",
        "flow",
        "USD",
        (
            "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
            "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
        ),
    ),
    Item("income_tax", "flow", "USD", ("IncomeTaxExpenseBenefit",)),
    Item(
        "net_income",
        "flow",
        "USD",
        ("NetIncomeLoss", "NetIncomeLossAvailableToCommonStockholdersBasic", "ProfitLoss"),
    ),
    Item(
        "operating_cash_flow",
        "flow",
        "USD",
        (
            "NetCashProvidedByUsedInOperatingActivities",
            "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
        ),
    ),
    Item("capital_expenditure", "flow", "USD", ("PaymentsToAcquirePropertyPlantAndEquipment",)),
    Item(
        "dividends_paid", "flow", "USD", ("PaymentsOfDividends", "PaymentsOfDividendsCommonStock")
    ),
    Item(
        "eps_basic",
        "per_share",
        "USD/shares",
        ("EarningsPerShareBasic", "EarningsPerShareBasicAndDiluted"),
    ),
    Item(
        "eps_diluted",
        "per_share",
        "USD/shares",
        ("EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted"),
    ),
    Item("shares_basic", "shares", "shares", ("WeightedAverageNumberOfSharesOutstandingBasic",)),
    Item(
        "shares_diluted", "shares", "shares", ("WeightedAverageNumberOfDilutedSharesOutstanding",)
    ),
    Item(
        "cash",
        "balance",
        "USD",
        (
            "CashAndCashEquivalentsAtCarryingValue",
            "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
            "Cash",
        ),
    ),
    Item("current_assets", "balance", "USD", ("AssetsCurrent",)),
    Item("assets", "balance", "USD", ("Assets",)),
    Item("current_liabilities", "balance", "USD", ("LiabilitiesCurrent",)),
    Item("liabilities", "balance", "USD", ("Liabilities",)),
    Item("long_term_debt", "balance", "USD", ("LongTermDebtNoncurrent", "LongTermDebt")),
    Item(
        "equity",
        "balance",
        "USD",
        (
            "StockholdersEquity",
            "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
        ),
    ),
    Item("shares_outstanding", "balance", "shares", ("CommonStockSharesOutstanding",)),
)

#: A quarter is 80 to 100 days, a year 350 to 380; anything else is cumulative or odd.
QUARTER = (80, 100)
YEAR = (350, 380)

COLUMNS = {
    "cik": pl.String,
    "item": pl.String,
    "period_start": pl.Date,
    "period_end": pl.Date,
    "days": pl.Int32,
    "value": pl.Float64,
    "unit": pl.String,
    "concept": pl.String,
    "accession": pl.String,
    "filed": pl.Date,
    "form": pl.String,
    "fiscal_year": pl.Int32,
    "fiscal_period": pl.String,
    "derived": pl.Boolean,
}


def concepts() -> list[str]:
    """Every concept some item is taken from: what to read from ``financial_facts``."""
    return sorted({concept for item in ITEMS for concept in item.concepts})


def _mapping() -> pl.DataFrame:
    return pl.DataFrame(
        [
            (item.name, item.kind, item.unit, concept, rank)
            for item in ITEMS
            for rank, concept in enumerate(item.concepts)
        ],
        schema=["item", "kind", "unit", "concept", "rank"],
        orient="row",
    )


def _between(column: str, bounds: tuple[int, int]) -> pl.Expr:
    return pl.col(column).is_between(*bounds)


def derive(facts: pl.DataFrame) -> pl.DataFrame:
    """The ``fundamentals`` rows *facts* (``financial_facts`` rows) support."""
    if facts.is_empty():
        return pl.DataFrame(schema=COLUMNS)
    picked = (
        facts.lazy()
        .filter(pl.col("taxonomy") == "us-gaap")
        .join(_mapping().lazy(), on=["concept", "unit"], how="inner")
        # One concept per item per filing and period: the best-ranked one it used.
        .sort("rank")
        .unique(
            ["cik", "accession", "item", "period_end", "days"], keep="first", maintain_order=True
        )
        .filter(
            pl.when(pl.col("kind") == "balance")
            .then(pl.col("days") == 0)
            .otherwise(pl.col("days") > 0)
        )
        .collect()
    )
    direct = picked.filter(
        (pl.col("days") == 0) | _between("days", QUARTER) | _between("days", YEAR)
    ).with_columns(derived=pl.lit(False))
    # Cumulative periods, years included, of additive items: the minuends.
    later = picked.filter((pl.col("kind") == "flow") & (pl.col("days") > QUARTER[1]))
    earlier = picked.filter(pl.col("kind") == "flow").select(
        "cik",
        "item",
        "period_start",
        pl.col("period_end").alias("cut"),
        pl.col("value").alias("before"),
        pl.col("filed").alias("before_filed"),
    )
    pairs = (
        later.join(earlier, on=["cik", "item", "period_start"], how="inner")
        .with_columns(gap=(pl.col("period_end") - pl.col("cut")).dt.total_days())
        .filter(_between("gap", QUARTER) & (pl.col("before_filed") <= pl.col("filed")))
        # The earlier period as known when the later one was filed.
        .sort("before_filed")
        .unique(["cik", "item", "accession", "period_end", "days"], keep="last")
    )
    quarters = pairs.select(
        "cik",
        "item",
        (pl.col("cut") + pl.duration(days=1)).alias("period_start"),
        "period_end",
        pl.col("gap").cast(pl.Int32).alias("days"),
        (pl.col("value") - pl.col("before")).alias("value"),
        "unit",
        "concept",
        "accession",
        "filed",
        "form",
        "fiscal_year",
        "fiscal_period",
        pl.lit(True).alias("derived"),
    )
    # A quarter the same filing reported directly wins over the difference.
    reported = direct.filter(_between("days", QUARTER)).select(
        "cik", "item", "accession", "period_end"
    )
    quarters = quarters.join(reported, on=["cik", "item", "accession", "period_end"], how="anti")
    # One row per key: a reported value before a derived one, then the longer
    # cumulative period's difference (a filer whose fiscal year moved can give two).
    return (
        pl.concat(
            [direct.select(list(COLUMNS)), quarters.sort("days").select(list(COLUMNS))],
            how="vertical_relaxed",
        )
        .cast(COLUMNS)
        .unique(
            ["cik", "item", "period_end", "days", "accession"], keep="first", maintain_order=True
        )
        .sort("cik", "item", "period_end", "filed", "days")
    )


def latest(rows: pl.DataFrame, as_of=None) -> pl.DataFrame:
    """Per issuer, item and period, the value of the latest filing filed on or before *as_of*."""
    if as_of is not None:
        rows = rows.filter(pl.col("filed") <= pl.lit(as_of).cast(pl.Date))
    return (
        rows.sort("filed", "accession")
        .unique(["cik", "item", "period_end", "days"], keep="last", maintain_order=False)
        .sort("cik", "item", "period_end", "days")
    )
