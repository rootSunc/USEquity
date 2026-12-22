from __future__ import annotations

from equitylake_core.spec import DatasetSpec, Rule

from usequity.datasets import flags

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
        "the bars before this one had no trades for 20 sessions or more (the vendor repeats the "
        "last price): the previous close is too old for a daily return, so ret and retx are empty"
    ),
    DELISTING_RETURN_ESTIMATED: (
        "the delisting value is the last close (a merger without known terms that looks like "
        "cash, a SPAC returning its trust, or a fund closing): the delisting return is 0"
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
}
#: Where a delisting return's value comes from.
BASES = ("cash_merger", "stock_merger", "worthless", "last_close")

SPEC = DatasetSpec(
    name="returns",
    schema_version=2,
    description=(
        "One row per row of `daily_bars`, like CRSP's daily RET and RETX, derived from the "
        "bars, `adj_factors`, `corporate_actions`, `security_events` and `filings` and "
        "recomputed when they change. `ret` is the total return from the close on `prev_date` "
        "(the security's previous bar, under whatever ticker it had) to this close, cash "
        "dividends and spin-offs included: (close + dividend + distribution) / previous close "
        "- 1, in post-split shares. `retx` leaves the distributions out. Both are empty on a "
        "security's first bar, and flagged `stale_prev` after 20 or more bars without a trade "
        "(the vendor repeats the last price on a day nothing trades). Also empty on a tenfold "
        "print the next bar takes back, and on a bar where `adj_factors` infers a split. "
        "On a delisted security's last bar, `delisting_return` is the "
        "return from that close to what a holder got: an Alpaca merger's cash, or its shares at "
        "the acquirer's close (plus cash); nothing for a worthless removal. A merger without "
        "Alpaca's terms where the target filed no 425 (cash-like), a SPAC that liquidated, or "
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
