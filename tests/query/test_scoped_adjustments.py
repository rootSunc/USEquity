"""A small adjusted read keeps every ticker of a selected security."""

from datetime import date

import polars as pl
import pytest
from polars.testing import assert_frame_equal

from usequity.intervals import attach
from usequity.query.adjust import SplitAdjustment, _cumulative, _factor_symbols

OLD = date(2020, 1, 2)
NOW = date(2026, 1, 2)


@pytest.mark.parametrize("with_action", [True, False])
def test_scoped_adjustment_matches_full_history(with_action):
    bars = pl.DataFrame({"symbol": ["NEW"], "trade_date": [NOW], "security_id": ["S"]})
    history = pl.DataFrame(
        {
            "symbol": ["OLD", "NEW", "OTHER"],
            "start_date": [OLD, NOW, OLD],
            "end_date": [date(2025, 12, 31), None, None],
            "security_id": ["S", "S", "T"],
        }
    )
    factors = pl.DataFrame(
        {
            "symbol": ["OLD", "OTHER"],
            "ex_date": [OLD, OLD],
            "price_factor": [0.5, 0.1],
            "share_factor": [0.5, 0.1],
            "dividend_factor": [0.92, 0.98],
        }
    )
    if not with_action:
        factors = factors.tail(1)
    requests = []

    def read(name, *, symbols=None, missing_ok):
        if name == "security_attributes":
            return history
        requests.append(symbols)
        return factors if symbols is None else factors.filter(pl.col("symbol").is_in(symbols))

    actual = SplitAdjustment().factors(bars, NOW, NOW, read)
    expected = _cumulative(bars, attach(factors, history, "ex_date"))
    assert_frame_equal(actual, expected)
    assert requests[0] == ["NEW", "OLD"]
    assert len(requests) == (1 if with_action else 2)


def test_unknown_owner_does_not_narrow_the_read():
    bars = pl.DataFrame({"symbol": ["A"], "security_id": [None]})
    assert _factor_symbols(bars, bars) is None
    assert _factor_symbols(bars.drop("security_id"), bars) is None
