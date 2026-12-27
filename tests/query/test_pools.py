from datetime import date

import polars as pl

from usequity.datasets.securities import types
from usequity.query.universe import spans

D = [date(2026, 3, d) for d in (2, 3, 4, 5)]


def test_untyped_delisted_common_stock_is_typed_from_its_name():
    securities = pl.DataFrame(
        {
            "symbol": ["FMER", "BREpA", "COWNL", "AAPL", "XYZ"],
            "name": [
                "FIRSTMERIT CORP",
                "BRE PROP 8.50% SER-A CUM PRF",
                "Cowen Inc. 7.75% Senior Notes due 2033",
                "Apple Inc.",
                None,
            ],
            "asset_type": [None, None, None, "CS", None],
        }
    )
    typed = types.infer(securities)
    assert typed.select("asset_type", "type_basis").rows() == [
        ("CS", "name"),
        (None, None),
        (None, None),
        ("CS", "vendor"),
        (None, None),
    ]


def _market(shares_filed: date):
    securities = pl.DataFrame({"security_id": ["A", "B", "E"], "asset_type": ["CS", "CS", "ETF"]})
    history = pl.DataFrame(
        {
            "symbol": ["AAA", "BBB", "BBX", "ETF"],
            "security_id": ["A", "B", "B", "E"],
            "start_date": [None, None, D[2], None],
            "end_date": [None, D[1], None, None],
        },
        schema={
            "symbol": pl.String,
            "security_id": pl.String,
            "start_date": pl.Date,
            "end_date": pl.Date,
        },
    )
    bars = pl.DataFrame(
        {
            "trade_date": [d for d in D for _ in range(3)],
            "symbol": [s for d in D for s in ("AAA", "BBX" if d >= D[2] else "BBB", "ETF")],
            # B is worth more until its price falls on D[2]; the ETF is worth most but is no stock.
            "close": [10.0, 30.0, 1e6, 10.0, 30.0, 1e6, 10.0, 1.0, 1e6, 10.0, 1.0, 1e6],
        }
    )
    shares = pl.DataFrame(
        {
            "security_id": ["A", "B", "B"],
            "filed": [date(2026, 1, 1), date(2026, 1, 1), shares_filed],
            "as_of_date": [date(2025, 12, 31)] * 3,
            "shares": [100.0, 100.0, 1.0],
        }
    )
    return spans("market_cap", securities, history, bars=bars, sessions=D, shares=shares, count=1)


def test_market_cap_uses_the_previous_close_and_counts_filed_before_the_day():
    # D[3] picks AAA: BBX's close fell on D[2]. D[2] still sees the close of D[1].
    assert _market(date(2025, 1, 1)).rows() == [
        ("AAA", D[3], D[3]),
        ("BBB", D[1], D[1]),
        ("BBX", D[2], D[2]),
    ]
    # A count filed on D[2] is first used on D[3].
    assert _market(D[2]).rows() == _market(date(2025, 1, 1)).rows()


def test_market_cap_does_not_look_ahead():
    full = _market(D[1])
    # Filed on D[1], B's count of 1 share takes over on D[2]: AAA leads from D[2].
    assert full.rows() == [("AAA", D[2], D[3]), ("BBB", D[1], D[1])]
