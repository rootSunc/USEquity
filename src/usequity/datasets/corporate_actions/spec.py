from __future__ import annotations

from datetime import time, timedelta

from equitylake_core.coverage import Coverage
from equitylake_core.spec import DatasetSpec, Rule

#: Actions that change the number of shares: ``split_from`` shares become ``split_to``.
SHARE_ACTIONS = ("split", "reverse_split", "stock_dividend")
MERGERS = ("cash_merger", "stock_merger")
ACTIONS = (*SHARE_ACTIONS, "cash_dividend", "spin_off", *MERGERS, "rights", "worthless")
#: The source whose split-family rows are kept as a check on Massive's.
CHECKER = "alpaca"
#: How a split-family row compares with the other source's report of it.
CHECKS = ("both", "ratio_differs", "unconfirmed", "alpaca_only")

SPEC = DatasetSpec(
    name="corporate_actions",
    description=(
        "Corporate actions, one row per event and source, under the ticker the security "
        "traded under on the ex-date (a split Massive reports under today's ticker is "
        "rewritten when the security had another ticker then). Splits, reverse splits and "
        "cash dividends are Massive's; spin-offs, mergers, rights and worthless removals "
        "Alpaca's (mergers from 2020). Alpaca's splits, reverse splits and stock dividends "
        "since 2016 are kept beside Massive's as a check: `cross_check` says whether the other "
        "source reports the event within three days, and a Massive split Alpaca calls a "
        "stock dividend is one. Massive restates a spin-off as a split with an odd ratio "
        "(IBM 1000:1046); such a split is dropped when Alpaca reports a spin-off of the same "
        "ticker within three days. Spin-offs and share exchanges the vendors lack or report as "
        "splits come from issuer filings (`source` is `sec`) and replace those splits. One security can have several actions on one day; `seq` "
        "numbers them."
    ),
    columns={
        "ex_date": "DATE",
        "symbol": "VARCHAR",
        # One of ACTIONS. A merger's date is the day it took effect.
        "action_type": "VARCHAR",
        "seq": "INTEGER",
        # A split, reverse split or stock dividend turns `split_from` shares into `split_to`.
        "split_from": "DOUBLE",
        "split_to": "DOUBLE",
        # Cash per share, in `currency`: a dividend, or a merger's cash consideration.
        "cash": "DOUBLE",
        "currency": "VARCHAR",
        # Each share gets `new_shares` of `new_symbol`: a spin-off's new ticker, a stock
        # merger's acquirer, or the rights distributed.
        "new_symbol": "VARCHAR",
        "new_shares": "DOUBLE",
        # A cash dividend's "regular" or "special"; a merger's "cash", "stock" or
        # "stock_and_cash"; else the action, or a watchlist source's "odd_ratio".
        "kind": "VARCHAR",
        "source": "VARCHAR",
        # One of CHECKS for a split-family row since 2016 when Alpaca was asked; else null.
        "cross_check": "VARCHAR",
    },
    key=("ex_date", "symbol", "action_type", "seq"),
    time="ex_date",
    partition="year",
    # Refreshed as a whole: owed a refresh once a day has passed since the last.
    coverage=Coverage("day", by="write", lag=timedelta(days=1)),
    ready_at=time(6, 30),
    rules=(
        Rule("known_action", "action_type IN (" + ", ".join(f"'{a}'" for a in ACTIONS) + ")"),
        Rule(
            "shares_have_ratios",
            "action_type NOT IN ('split', 'reverse_split', 'stock_dividend') "
            "OR (split_from > 0 AND split_to > 0)",
        ),
        Rule("split_adds_shares", "action_type <> 'split' OR split_to > split_from"),
        Rule(
            "reverse_split_removes_shares",
            "action_type <> 'reverse_split' OR split_to < split_from",
        ),
        Rule("dividend_has_cash", "action_type <> 'cash_dividend' OR cash > 0"),
        Rule(
            "distribution_has_shares",
            "action_type NOT IN ('spin_off', 'rights') OR (new_symbol IS NOT NULL AND new_shares > 0)",
        ),
        Rule("cash_merger_has_cash", "action_type <> 'cash_merger' OR cash >= 0"),
        Rule("stock_merger_has_shares", "action_type <> 'stock_merger' OR new_shares > 0"),
        Rule(
            "known_cross_check",
            "cross_check IS NULL OR cross_check IN (" + ", ".join(f"'{c}'" for c in CHECKS) + ")",
        ),
    ),
)
