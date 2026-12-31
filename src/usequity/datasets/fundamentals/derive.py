"""Standard items from US GAAP and IFRS facts, with quarters derived from cumulative filings.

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
    #: IFRS (``ifrs-full``) concepts that mean this item, preferred first.
    ifrs_concepts: tuple[str, ...] = ()


#: An item's concepts are the same quantity under different names (the 2018
#: revenue standard renamed revenue; some filers tag basic and diluted EPS as
#: one). A concept that measures something else (net income to common
#: holders, profit including minority interests, cash including restricted
#: cash) is an item of its own, never a fallback: a fallback is used period by
#: period, and mixing definitions breaks quarters that must add up to a year.
#: Net income has one more way in: see :func:`_parent_profit`.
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
            "InterestAndDividendIncomeOperating",
        ),
        ("Revenue",),
    ),
    Item(
        "cost_of_revenue",
        "flow",
        "USD",
        ("CostOfRevenue", "CostOfGoodsAndServicesSold"),
        ("CostOfSales",),
    ),
    Item("gross_profit", "flow", "USD", ("GrossProfit",), ("GrossProfit",)),
    Item(
        "operating_income",
        "flow",
        "USD",
        ("OperatingIncomeLoss",),
        ("ProfitLossFromOperatingActivities",),
    ),
    Item(
        "pretax_income",
        "flow",
        "USD",
        (
            "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        ),
        ("ProfitLossBeforeTax",),
    ),
    Item(
        "income_tax",
        "flow",
        "USD",
        ("IncomeTaxExpenseBenefit",),
        ("IncomeTaxExpenseContinuingOperations",),
    ),
    Item(
        "net_income",
        "flow",
        "USD",
        ("NetIncomeLoss",),
        ("ProfitLossAttributableToOwnersOfParent", "ProfitLoss"),
    ),
    Item(
        "net_income_to_common", "flow", "USD", ("NetIncomeLossAvailableToCommonStockholdersBasic",)
    ),
    Item("profit_including_minority", "flow", "USD", ("ProfitLoss",), ("ProfitLoss",)),
    Item(
        "operating_cash_flow",
        "flow",
        "USD",
        ("NetCashProvidedByUsedInOperatingActivities",),
        ("CashFlowsFromUsedInOperatingActivities",),
    ),
    Item(
        "operating_cash_flow_continuing",
        "flow",
        "USD",
        ("NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",),
    ),
    Item(
        "capital_expenditure",
        "flow",
        "USD",
        ("PaymentsToAcquirePropertyPlantAndEquipment",),
        ("PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",),
    ),
    Item(
        "dividends_paid",
        "flow",
        "USD",
        ("PaymentsOfDividends",),
        ("DividendsPaid", "DividendsPaidClassifiedAsFinancingActivities"),
    ),
    Item("dividends_paid_common", "flow", "USD", ("PaymentsOfDividendsCommonStock",)),
    Item(
        "eps_basic",
        "per_share",
        "USD/shares",
        ("EarningsPerShareBasic", "EarningsPerShareBasicAndDiluted"),
        ("BasicEarningsLossPerShare",),
    ),
    Item(
        "eps_diluted",
        "per_share",
        "USD/shares",
        ("EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted"),
        ("DilutedEarningsLossPerShare",),
    ),
    Item(
        "shares_basic",
        "shares",
        "shares",
        ("WeightedAverageNumberOfSharesOutstandingBasic",),
        ("WeightedAverageShares",),
    ),
    Item(
        "shares_diluted",
        "shares",
        "shares",
        ("WeightedAverageNumberOfDilutedSharesOutstanding",),
        ("AdjustedWeightedAverageShares",),
    ),
    Item(
        "cash",
        "balance",
        "USD",
        ("CashAndCashEquivalentsAtCarryingValue", "Cash"),
        ("CashAndCashEquivalents",),
    ),
    Item(
        "cash_and_restricted",
        "balance",
        "USD",
        ("CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",),
    ),
    Item("current_assets", "balance", "USD", ("AssetsCurrent",), ("CurrentAssets",)),
    Item("assets", "balance", "USD", ("Assets",), ("Assets",)),
    Item(
        "current_liabilities",
        "balance",
        "USD",
        ("LiabilitiesCurrent",),
        ("CurrentLiabilities",),
    ),
    Item("liabilities", "balance", "USD", ("Liabilities",), ("Liabilities",)),
    Item("long_term_debt_noncurrent", "balance", "USD", ("LongTermDebtNoncurrent",)),
    Item("long_term_debt", "balance", "USD", ("LongTermDebt",)),
    Item(
        "equity",
        "balance",
        "USD",
        ("StockholdersEquity",),
        ("EquityAttributableToOwnersOfParent", "Equity"),
    ),
    Item(
        "equity_including_minority",
        "balance",
        "USD",
        ("StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",),
        ("Equity",),
    ),
    Item(
        "shares_outstanding",
        "balance",
        "shares",
        ("CommonStockSharesOutstanding",),
        ("NumberOfSharesOutstanding",),
    ),
)

NET = next((*item.concepts, *item.ifrs_concepts) for item in ITEMS if item.name == "net_income")
PROFIT = "ProfitLoss"
COMMON = "NetIncomeLossAvailableToCommonStockholdersBasic"
MINORITY = "NetIncomeLossAttributableToNoncontrollingInterest"
MINORITY_PARTS = (
    "NetIncomeLossAttributableToRedeemableNoncontrollingInterest",
    "NetIncomeLossAttributableToNonredeemableNoncontrollingInterest",
)
MINORITY_BALANCES = ("MinorityInterest", "RedeemableNoncontrollingInterestEquityCarryingAmount")

#: A quarter is 80 to 100 days, a year 350 to 380; anything else is cumulative or odd.
QUARTER = (80, 100)
YEAR = (350, 380)
#: The month a period ends in, as ``YYYY-MM``: its end less 15 days, so that a
#: 52/53-week year ending 2016-01-02 is December's, and one filing's 12-30 and
#: the next one's 12-31 are the same quarter.
PERIOD = (pl.col("period_end") - pl.duration(days=15)).dt.strftime("%Y-%m")
#: ``instant``, ``quarter`` or ``year``; null for a period of any other length.
PERIOD_TYPE = (
    pl.when(pl.col("days") == 0)
    .then(pl.lit("instant"))
    .when(pl.col("days").is_between(*QUARTER))
    .then(pl.lit("quarter"))
    .when(pl.col("days").is_between(*YEAR))
    .then(pl.lit("year"))
)

COLUMNS = {
    "cik": pl.String,
    "item": pl.String,
    "period_start": pl.Date,
    "period_end": pl.Date,
    "days": pl.Int32,
    "period_type": pl.String,
    "period": pl.String,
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
    named = {concept for item in ITEMS for concept in (*item.concepts, *item.ifrs_concepts)}
    return sorted(named | {MINORITY, *MINORITY_PARTS, *MINORITY_BALANCES})


def _mapping() -> pl.DataFrame:
    rows = [
        ("us-gaap", item.name, item.kind, item.unit, concept, rank)
        for item in ITEMS
        for rank, concept in enumerate(item.concepts)
    ]
    rows.extend(
        ("ifrs-full", item.name, item.kind, item.unit, concept, len(item.concepts) + rank)
        for item in ITEMS
        for rank, concept in enumerate(item.ifrs_concepts)
    )
    return pl.DataFrame(
        rows,
        schema=["taxonomy", "item", "kind", "unit", "concept", "rank"],
        orient="row",
    )


def _parent_profit(facts: pl.LazyFrame) -> pl.LazyFrame:
    """``ProfitLoss`` less the minority's share: net income for filings that do not state it.

    The same quantity by definition, so it can stand beside other filings' ``NetIncomeLoss`` in
    one series. It is taken only when the filing settles the minority's share: stated for the
    same period, or no minority interest anywhere in the filing. It is not when the filing gives
    common shareholders more than that. ``pit.py`` has the same rule in SQL.
    """
    usd = facts.filter((pl.col("taxonomy") == "us-gaap") & (pl.col("unit") == "USD"))
    period = ["cik", "accession", "period_start", "period_end"]

    def stated(concept: str, name: str) -> pl.LazyFrame:
        return (
            usd.filter((pl.col("concept") == concept) & (pl.col("days") > 0))
            .group_by(period)
            .agg(pl.col("value").max().alias(name))
        )

    any_minority = usd.filter(
        pl.col("concept").is_in([MINORITY, *MINORITY_PARTS, *MINORITY_BALANCES])
        & (pl.col("value") != 0)
    ).select("cik", "accession", held=pl.lit(True))
    share = pl.coalesce("whole", pl.col("part_0") + pl.col("part_1")).fill_null(
        pl.when(pl.col("held").is_null()).then(0.0)
    )
    net = facts.filter(
        pl.col("concept").is_in(NET)
        & ((pl.col("concept") != PROFIT) | (pl.col("taxonomy") != "us-gaap"))
        & (pl.col("unit") == "USD")
        & (pl.col("days") > 0)
    )
    frame = usd.filter((pl.col("concept") == PROFIT) & (pl.col("days") > 0)).join(
        net, on=["cik", "accession"], how="anti"
    )
    for concept, name in (
        (MINORITY, "whole"),
        (MINORITY_PARTS[0], "part_0"),
        (MINORITY_PARTS[1], "part_1"),
        (COMMON, "common"),
    ):
        frame = frame.join(stated(concept, name), on=period, how="left")
    return (
        frame.join(any_minority.unique(), on=["cik", "accession"], how="left")
        .with_columns(value=pl.col("value") - share)
        .filter(
            pl.col("value").is_not_null()
            & (pl.col("common") - pl.col("value") <= 0.01 * pl.col("value").abs()).fill_null(True)
        )
        .drop("whole", "part_0", "part_1", "common", "held")
        .with_columns(
            item=pl.lit("net_income"),
            kind=pl.lit("flow"),
            rank=pl.lit(0, dtype=pl.Int64),
        )
    )


def _between(column: str, bounds: tuple[int, int]) -> pl.Expr:
    return pl.col(column).is_between(*bounds)


def derive(facts: pl.DataFrame) -> pl.DataFrame:
    """Derive fundamentals, using EDGAR acceptance order when the facts carry it."""
    available = "accepted_at" if "accepted_at" in facts.columns else "filed"
    schema = (
        {**COLUMNS, "accepted_at": facts.schema[available]} if available != "filed" else COLUMNS
    )
    if facts.is_empty():
        return pl.DataFrame(schema=schema)
    # XBRL can use the same concepts for projections and future schedules.
    known = facts.lazy().filter(
        pl.col("taxonomy").is_in(["us-gaap", "ifrs-full"])
        & (pl.col("period_end") <= pl.col("filed"))
    )
    named = known.join(_mapping().lazy(), on=["taxonomy", "concept", "unit"], how="inner")
    mapped = (
        pl.concat([named, _parent_profit(known)], how="diagonal_relaxed")
        .filter(
            pl.when(pl.col("kind") == "balance")
            .then(pl.col("days") == 0)
            .otherwise(pl.col("days") > 0)
        )
        .with_columns(period_type=PERIOD_TYPE, period=PERIOD)
        .collect()
    )
    # One concept per item per filing and period: the best-ranked one it used.
    # Sorting on every column that can differ makes the pick independent of row order.
    picked = mapped.sort("rank", "period_end", "days", "value").unique(
        ["cik", "accession", "item", "period", "period_type", "days"],
        keep="first",
        maintain_order=True,
    )
    direct = picked.filter(pl.col("period_type").is_not_null()).with_columns(derived=pl.lit(False))
    later = picked.filter((pl.col("kind") == "flow") & (pl.col("days") > QUARTER[1]))
    # The subtrahend is the same taxonomy and concept, from any filing: never one definition minus another.
    earlier = mapped.filter(pl.col("kind") == "flow").select(
        "cik",
        "taxonomy",
        "item",
        "concept",
        "period_start",
        pl.col("period_end").alias("cut"),
        pl.col("value").alias("before"),
        pl.col(available).alias("before_available"),
        pl.col("accession").alias("before_accession"),
    )
    pairs = (
        later.join(earlier, on=["cik", "taxonomy", "item", "concept", "period_start"], how="inner")
        .with_columns(gap=(pl.col("period_end") - pl.col("cut")).dt.total_days())
        .filter(_between("gap", QUARTER) & (pl.col("before_available") <= pl.col(available)))
        .with_columns(same_filing=pl.col("before_accession") == pl.col("accession"))
        .sort("before_available", "same_filing", "before_accession", "cut")
        .unique(["cik", "item", "accession", "period_end", "days"], keep="last")
    )
    quarters = pairs.select(
        pl.col("days").alias("span"),
        "cik",
        "item",
        (pl.col("cut") + pl.duration(days=1)).alias("period_start"),
        "period_end",
        pl.col("gap").cast(pl.Int32).alias("days"),
        pl.lit("quarter").alias("period_type"),
        PERIOD.alias("period"),
        (pl.col("value") - pl.col("before")).alias("value"),
        "unit",
        "concept",
        "accession",
        "filed",
        "form",
        "fiscal_year",
        "fiscal_period",
        pl.lit(True).alias("derived"),
        *(("accepted_at",) if available != "filed" else ()),
    )
    # A quarter the same filing reported directly wins over the difference.
    reported = direct.filter(pl.col("period_type") == "quarter").select(
        "cik", "item", "accession", "period"
    )
    quarters = quarters.join(reported, on=["cik", "item", "accession", "period"], how="anti")
    # One row per key: a reported value before a derived one, then the longer
    # cumulative period's difference (a filer whose fiscal year moved, or that
    # reports since inception, can give two); the rest only fixes the order.
    quarters = quarters.sort("span", "period_end", "value", descending=[True, False, False]).drop(
        "span"
    )
    return (
        pl.concat(
            [direct.select(list(schema)), quarters.select(list(schema))],
            how="vertical_relaxed",
        )
        .cast(schema)
        .unique(
            ["cik", "item", "period", "period_type", "accession"],
            keep="first",
            maintain_order=True,
        )
        .sort("cik", "item", "period_end", "filed", "days")
    )
