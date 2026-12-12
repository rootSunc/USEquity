from __future__ import annotations

from equitylake_core.spec import DatasetSpec, Rule

from usequity.datasets import flags

MISSING_PRIOR_CLOSE = "missing_prior_close"
DIVIDEND_EXCEEDS_PRICE = "dividend_exceeds_price"
MISSING_SPIN_OFF_PRICE = "missing_spin_off_price"
SPLIT_NOT_IN_PRICES = "split_not_in_prices"
FLAGS = {
    MISSING_PRIOR_CLOSE: (
        "no close before the ex-date to price the dividend against: the dividend is left out"
    ),
    DIVIDEND_EXCEEDS_PRICE: (
        "the dividend is not less than the prior close: the dividend is left out"
    ),
    MISSING_SPIN_OFF_PRICE: "a spin-off's new shares have no price: the spin-off is left out",
    SPLIT_NOT_IN_PRICES: (
        "the closes around the ex-date do not move by the split's ratio: the split is left out"
    ),
}

SPEC = DatasetSpec(
    name="adj_factors",
    description=(
        "One row per ex-date on which a corporate action changes the scale of earlier prices, "
        "under the ticker of that day, like CRSP's cfacpr and cfacshr but per day. "
        "`share_factor` is the day's multiplier for every earlier per-share quantity from "
        "splits, reverse splits and stock dividends (a 2-for-1 split is 0.5; earlier volumes "
        "are divided by it). `price_factor` is the same for earlier prices and adds spin-offs, "
        "by the parent's share of the combined value at the ex-date close. `dividend_factor` "
        "is cash dividends, for total returns. A price is restated by the product of the rows "
        "after it, through every ticker the security had. A split counts when the closes "
        "around it move by its ratio, or when its ratio is too small to tell (under 1.5); "
        "one the closes do not show is left out and flagged. A row is absent when nothing "
        "changes."
    ),
    columns={
        "ex_date": "DATE",
        "symbol": "VARCHAR",
        "price_factor": "DOUBLE",
        "share_factor": "DOUBLE",
        "dividend_factor": "DOUBLE",
        "flags": "VARCHAR[]",
    },
    key=("ex_date", "symbol"),
    time="ex_date",
    rules=(
        Rule("price_factor_positive", "price_factor > 0"),
        Rule("share_factor_positive", "share_factor > 0"),
        Rule("dividend_factor_positive", "dividend_factor > 0"),
        flags.declared(FLAGS),
    ),
)
