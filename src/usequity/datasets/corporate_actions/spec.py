from __future__ import annotations

from datetime import timedelta

from equitylake_core.coverage import Coverage
from equitylake_core.spec import DatasetSpec, Rule

SPEC = DatasetSpec(
    name="corporate_actions",
    description=(
        "Splits, cash dividends and spin-offs. `symbol` is the ticker the security traded "
        "under on the ex-date, so a split Massive reports under today's ticker is rewritten "
        "when the security had another ticker then. Massive restates a spin-off as a split "
        "with an odd ratio (IBM 1000:1046); such a split is dropped when Alpaca reports a "
        "spin-off of the same ticker within three days, and the spin-off is stored instead. "
        "One security can have several actions on one day; `seq` numbers them."
    ),
    columns={
        "ex_date": "DATE",
        "symbol": "VARCHAR",
        # "split", "dividend" or "spin_off".
        "action": "VARCHAR",
        "seq": "INTEGER",
        # A split turns `split_from` shares into `split_to` shares. Null for a dividend.
        "split_from": "DOUBLE",
        "split_to": "DOUBLE",
        # Cash per share, in `currency`. Null for a split.
        "cash": "DOUBLE",
        "currency": "VARCHAR",
        # A spin-off gives `new_shares` of `new_symbol` (its ticker on the ex-date) per share.
        "new_symbol": "VARCHAR",
        "new_shares": "DOUBLE",
        # The vendor's dividend type (CD, SC, ...), or "split" or "spin_off".
        "kind": "VARCHAR",
        "source": "VARCHAR",
    },
    key=("ex_date", "symbol", "action", "seq"),
    time="ex_date",
    partition="year",
    # Refreshed as a whole: owed a refresh once a day has passed since the last.
    coverage=Coverage("day", by="write", lag=timedelta(days=1)),
    rules=(
        Rule("known_action", "action IN ('split', 'dividend', 'spin_off')"),
        Rule("split_has_ratios", "action <> 'split' OR (split_from > 0 AND split_to > 0)"),
        Rule("dividend_has_cash", "action <> 'dividend' OR cash > 0"),
        Rule(
            "spin_off_has_shares",
            "action <> 'spin_off' OR (new_symbol IS NOT NULL AND new_shares > 0)",
        ),
    ),
)
