from __future__ import annotations

from equitylake_core.spec import DatasetSpec, Rule

from usequity.datasets import flags

MISSING_PRIOR_CLOSE = "missing_prior_close"
DIVIDEND_EXCEEDS_PRICE = "dividend_exceeds_price"
MISSING_SPIN_OFF_PRICE = "missing_spin_off_price"
SPLIT_NOT_IN_PRICES = "split_not_in_prices"
SPLIT_REDATED = "split_redated"
SPLIT_INFERRED = "split_inferred"
SUSPECTED_UNRECORDED_SPLIT = "suspected_unrecorded_split"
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
    SPLIT_REDATED: (
        "the closes show the split on a later session than its ex-date, within ten days: "
        "it counts on that session"
    ),
    SPLIT_INFERRED: (
        "no source records a split, but the close jumped at least tenfold, stayed there, "
        "volume fell by about as much, and the issuer filed an 8-K item 5.03 within 30 days: "
        "a reverse split of the nearest usual ratio counts on that session"
    ),
    SUSPECTED_UNRECORDED_SPLIT: (
        "the same as split_inferred without the 8-K item 5.03: nothing counts, the row only "
        "marks the session"
    ),
}

SPEC = DatasetSpec(
    name="adj_factors",
    schema_version=3,
    description=(
        "One row per ex-date on which a corporate action changes the scale of earlier prices, "
        "under the ticker of that day, like CRSP's cfacpr and cfacshr but per day. "
        "`share_factor` is the day's multiplier for every earlier per-share quantity from "
        "splits, reverse splits and stock dividends (a 2-for-1 split is 0.5; earlier volumes "
        "are divided by it). `price_factor` is the same for earlier prices and adds spin-offs, "
        "by the parent's share of the combined value at the ex-date close. An exchange of every "
        "share for new ones under the same ticker counts as a split when the closes show it. "
        "`dividend_factor` "
        "is cash dividends, for total returns. A price is restated by the product of the rows "
        "after it, through every ticker the security had. A split counts when the closes "
        "around it move by its ratio, or when its ratio is too small to tell (under 1.5); "
        "equivalent reverse splits for one security on the same effective session count once "
        "even across ticker changes. A split shown only on a later session within ten days counts there and is "
        "flagged `split_redated`, and one they do not show is left out and flagged. A reverse "
        "split no source records but the closes, volume and an 8-K item 5.03 point to is "
        "counted and flagged `split_inferred`; without the 8-K it is only marked. A row is "
        "absent when nothing changes."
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
