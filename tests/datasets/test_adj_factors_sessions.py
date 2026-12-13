"""Derivation given only the sessions it reads returns what it returns given them all."""

from __future__ import annotations

import random
from datetime import date, timedelta

import polars as pl
import pytest

from usequity.datasets.adj_factors import derive, needed_sessions
from usequity.datasets.corporate_actions.source import SCHEMA

START = date(2020, 1, 1)
DAYS = 400


def _universe(seed: int):
    """Tickers that halt, rename, get reused, spin off and pay dividends declared ahead."""
    rng = random.Random(seed)
    symbols = [f"T{n}" for n in range(12)]
    bars, history, actions = [], [], []
    for n, symbol in enumerate(symbols):
        first = rng.randrange(0, 60)
        last = DAYS - rng.randrange(0, 60)
        for day in range(first, last):
            if rng.random() < 0.15:  # halts and gaps, some long
                continue
            if 150 < day < 150 + rng.choice([0, 0, 30]):
                continue
            bars.append((symbol, START + timedelta(days=day), rng.uniform(5, 200)))
        # Every other ticker is renamed partway; the old name is later reused.
        if n % 2:
            cut = START + timedelta(days=rng.randrange(100, 300))
            history += [
                (symbol, date(1970, 1, 1), cut - timedelta(days=1), f"S{n}"),
                (f"{symbol}X", cut, None, f"S{n}"),
                (symbol, cut + timedelta(days=20), None, f"R{n}"),
            ]
            for day in range((cut - START).days, DAYS, 3):
                bars.append((f"{symbol}X", START + timedelta(days=day), rng.uniform(5, 200)))
        else:
            history.append((symbol, date(1970, 1, 1), None, f"S{n}"))
    tickers = symbols + [f"{s}X" for s in symbols[1::2]] + ["NOBARS"]
    for _ in range(300):
        symbol = rng.choice(tickers)
        ex = START + timedelta(days=rng.randrange(-30, DAYS + 200))  # some after the last session
        kind = rng.choices(["cash_dividend", "split", "reverse_split", "spin_off"], [8, 2, 1, 1])[0]
        shares = kind in ("split", "reverse_split")
        alone = shares and rng.random() < 0.3
        actions.append(
            {
                "ex_date": ex,
                "symbol": symbol,
                "action_type": kind,
                "seq": 0,
                "cash": rng.uniform(0.1, 3) if kind == "cash_dividend" else None,
                "currency": rng.choice(["USD", "USD", "CAD"]) if kind == "cash_dividend" else None,
                "split_from": (1.0 if kind == "split" else float(rng.choice([5, 10])))
                if shares
                else None,
                "split_to": (float(rng.choice([2, 3, 4])) if kind == "split" else 1.0)
                if shares
                else None,
                "new_symbol": rng.choice(tickers + ["NEW"]) if kind == "spin_off" else None,
                "new_shares": rng.uniform(0.1, 1) if kind == "spin_off" else None,
                "kind": kind,
                # An Alpaca-only split counts only when the closes around it show it.
                "source": "alpaca" if alone else "massive",
                "cross_check": "alpaca_only" if alone else None,
            }
        )
    frame = pl.DataFrame(actions)
    actions = frame.select(
        [
            pl.col(c).cast(t) if c in frame.columns else pl.lit(None, t).alias(c)
            for c, t in SCHEMA.items()
        ]
    )
    bars = pl.DataFrame(bars, schema=["symbol", "trade_date", "close"], orient="row").unique(
        ["symbol", "trade_date"], keep="first"
    )
    history = pl.DataFrame(
        history,
        schema={
            "symbol": pl.String,
            "start_date": pl.Date,
            "end_date": pl.Date,
            "security_id": pl.String,
        },
        orient="row",
    )
    return actions, bars, history


@pytest.mark.parametrize("seed", range(25))
def test_the_needed_sessions_give_the_same_factors(seed):
    actions, bars, history = _universe(seed)
    full = derive(actions, bars, history)
    kept = needed_sessions(actions, bars.select("symbol", "trade_date"), history)
    trimmed = bars.join(kept, on=["symbol", "trade_date"], how="semi")
    assert trimmed.height < bars.height
    assert derive(actions, trimmed, history).equals(full)
    assert full.height  # the universe makes factors at all


def test_a_ticker_whose_only_event_precedes_its_bars_keeps_its_flagged_row():
    actions, _, _ = _universe(0)
    late = actions.head(1).with_columns(
        symbol=pl.lit("LATE"),
        action_type=pl.lit("cash_dividend"),
        ex_date=pl.lit(date(2020, 1, 5)),
        cash=pl.lit(1.0),
        currency=pl.lit("USD"),
    )
    bars = pl.DataFrame(
        {
            "symbol": ["LATE", "LATE", "OTHER"],
            "trade_date": [date(2020, 3, 1), date(2020, 3, 2), date(2020, 3, 3)],
            "close": [10.0, 11.0, 5.0],
        }
    )
    full = derive(late, bars)
    assert full["flags"].to_list() == [["missing_prior_close"]]
    kept = needed_sessions(late, bars.select("symbol", "trade_date"))
    assert derive(late, bars.join(kept, on=["symbol", "trade_date"], how="semi")).equals(full)
