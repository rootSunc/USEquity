from __future__ import annotations

from equitylake_core.spec import DatasetSpec, Rule

from usequity.datasets import flags
from usequity.datasets.adj_factors.spec import MISSING_SPIN_OFF_PRICE

DELISTING_RETURN_ESTIMATED = "delisting_return_estimated"
DELISTING_RETURN_MISSING = "delisting_return_missing"
STALE_PREV = "stale_prev"
SUSPECTED_BAD_PRINT = "suspected_bad_print"
SPLIT_INFERRED = "split_inferred"
SUSPECTED_UNRECORDED_SPLIT = "suspected_unrecorded_split"
SUSPECTED_REVERSE_MERGER = "suspected_reverse_merger"
#: The flags that leave a bar's ret and retx empty.
NO_RETURN = (STALE_PREV, SUSPECTED_BAD_PRINT, SPLIT_INFERRED)
FLAGS = {
    STALE_PREV: (
        "at least 20 preceding bars without trades or more than 30 calendar days from a "
        "reverse split to its next bar, a gap of at least 180 days or a tenfold jump "
        "across more than 30 days make the prior close stale"
    ),
    DELISTING_RETURN_ESTIMATED: (
        "the delisting value is a noncash property estimate, an issuer redemption estimate, "
        "a merger's terms where holders chose between cash and shares or got a right that never "
        "traded, or the last close (a merger without terms or a price for its shares, whose "
        "terms no filing confirms and are more than 25% from that close, or whose "
        "cash is less than it and not all that was paid, a SPAC returning its trust, or a fund closing); only the last close forces a zero return"
    ),
    DELISTING_RETURN_MISSING: (
        "the security left with no known value after its last bar: the delisting return is empty"
    ),
    SUSPECTED_BAD_PRINT: (
        "the close moved tenfold or more and the next bar's close came back near the one "
        "before (the bar itself is kept in daily_bars): ret and retx of both bars are empty"
    ),
    SPLIT_INFERRED: (
        "adj_factors infers a reverse split no source records on this bar; its ratio is the "
        "usual one nearest the jump, so the day's own move is unknown: ret and retx are empty"
    ),
    SUSPECTED_UNRECORDED_SPLIT: (
        "adj_factors marks this bar as a likely reverse split no source records, without the "
        "8-K to count it: ret and retx are as the closes give them"
    ),
    SUSPECTED_REVERSE_MERGER: (
        "the close moved tenfold or more within five days of a change of the security's name "
        "or ticker, with no split to explain it: another company may have taken the listing "
        "over; ret and retx are as the closes give them"
    ),
    MISSING_SPIN_OFF_PRICE: (
        "shares of another company were distributed on this bar and no price for them is held: "
        "ret leaves their value out, so it is too low"
    ),
}
#: Where a delisting return's value comes from.
BASES = (
    "cash_merger",
    "stock_merger",
    "worthless",
    "last_close",
    "continuation",
    "redemption_estimate",
    "cash_distribution",
    "otc_stock_merger",
    "otc_cash_merger",
    "otc_liquidation",
    "otc_no_recovery",
    "otc_property_estimate",
)

SPEC = DatasetSpec(
    name="returns",
    schema_version=8,
    description=(
        "One row per row of `daily_bars`, like CRSP's daily RET and RETX, derived from the "
        "bars, `adj_factors`, `corporate_actions` and `security_events` and "
        "recomputed when they change. `ret` is the total return from the close on `prev_date` "
        "(the security's previous bar, under whatever ticker it had) to this close, cash "
        "dividends and spin-offs included: (close + dividend + distribution) / previous close "
        "- 1, in post-split shares. `retx` leaves the distributions out. Both are empty on a "
        "security's first bar, and flagged `stale_prev` after 20 or more bars without a trade "
        "or when a reverse split precedes its first subsequent bar by over 30 calendar days. "
        "Also empty after a gap of 180 calendar days, a tenfold move across more than 30 "
        "days or a tenfold "
        "print the next bar takes back, and on a bar where `adj_factors` infers a split. "
        "On a delisted security's last bar, `delisting_return` is the "
        "return from that close to what a holder got: a reported merger’s cash, or its shares at "
        "the first traded close in the delivered units within ten days (plus cash); nothing "
        "for a worthless removal or confirmed cancellation without recovery. A documented "
        "change of trading line across two security IDs uses the first traded close of the "
        "identified receiving class, adjusted for the exchange ratio (`continuation`). This "
        "bridges the two lines and is not a cash exit. Values are retrospective. An issuer's "
        "approximate per-share amount for full liquidation uses `redemption_estimate` and "
        "carries `delisting_return_estimated`. Reviewed `otc_settlements` supply total "
        "cash per original share for `otc_cash_merger` and `otc_liquidation`, or zero "
        "for `otc_no_recovery`. `otc_property_estimate` uses the issuer fair value of the "
        "original class’s entire noncash distribution at emergence and carries "
        "`delisting_return_estimated`. `otc_stock_merger` includes the delivered shares at "
        "the first traded close of the confirmed class within ten days of the OTC event. "
        "A settled non-traded trust unit or contingent right received directly at an "
        "exchange exit uses `cash_distribution`, including initial merger cash once. "
        "These outcomes can be determined long after trading stopped. "
        "Where a merger also paid a contingent value right or an escrow claim that never "
        "traded, the value is the cash, or the last close where that is higher, since it "
        "prices the rest. Where holders chose between cash and shares, it is the choice whose "
        "value is nearest the last close, which prices what holders who had not chosen got, or "
        "that close where it is more than 10% from each. Both are "
        "flagged `delisting_return_estimated`. "
        "A merger without known terms or without a price here for the shares paid, one whose terms "
        "no filing confirms and are more than 25% from the last close, a SPAC that "
        "liquidated, or "
        "an exchange-traded fund or note that closed is valued at the last close and flagged "
        "`delisting_return_estimated`; an unknown terminal value is flagged "
        "`delisting_return_missing`. Events without a last trade have no terminal row. "
        "`delisting_basis` says which. Compound `ret` with `delisting_return` on that day."
    ),
    columns={
        "trade_date": "DATE",
        "symbol": "VARCHAR",
        "prev_date": "DATE",
        "ret": "DOUBLE",
        "retx": "DOUBLE",
        "delisting_return": "DOUBLE",
        "delisting_basis": "VARCHAR",
        "flags": "VARCHAR[]",
    },
    key=("trade_date", "symbol"),
    time="trade_date",
    partition="month",
    rules=(
        Rule(
            "returns_have_a_previous_close",
            "(ret IS NULL) = (prev_date IS NULL OR list_has_any(flags, ["
            + ", ".join(f"'{flag}'" for flag in NO_RETURN)
            + "]::VARCHAR[]))",
        ),
        Rule("previous_close_is_earlier", "prev_date IS NULL OR prev_date < trade_date"),
        Rule(
            "basis_known",
            "delisting_basis IS NULL OR delisting_basis IN ("
            + ", ".join(f"'{basis}'" for basis in BASES)
            + ")",
        ),
        Rule(
            "delisting_return_has_a_basis",
            "delisting_return IS NULL OR delisting_basis IS NOT NULL",
        ),
        Rule(
            "missing_has_no_value",
            f"NOT list_contains(flags, '{DELISTING_RETURN_MISSING}') OR delisting_return IS NULL",
        ),
        flags.declared(FLAGS),
    ),
)
