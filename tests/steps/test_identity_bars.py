"""The identity step reads ``daily_bars`` once, however many tickers its rules ask about."""

from datetime import date

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError
from equitylake_core.lake import Lake

from usequity import REGISTRY
from usequity.query.lake import USLake
from usequity.steps import identity

FIRST, SECOND = date(2024, 1, 2), date(2024, 1, 3)


def test_tickers_are_answered_from_one_read_of_the_bars(tmp_path, monkeypatch):
    try:
        lake = USLake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))
    rows = [
        (SECOND, "BBB", 21.0, 5),
        (FIRST, "BBB", 20.0, 5),
        (FIRST, "AAA", 10.0, 5),
        (SECOND, "AAA", 11.0, 0),  # a price carried over a day without trades
        (FIRST, "CCC", 30.0, 5),
    ]
    with lake.write("bars") as write:
        write.put(
            "daily_bars",
            pl.DataFrame(
                rows, schema=["trade_date", "symbol", "close", "volume"], orient="row"
            ).with_columns(
                *(pl.col("close").alias(name) for name in ("open", "high", "low", "last")),
                close_basis=pl.lit("last_sale"),
            ),
        )
        write.commit()
    bars = identity._evidence(lake).bars
    opened = []
    catalog = Lake.catalog
    monkeypatch.setattr(Lake, "catalog", lambda *a, **k: opened.append(1) or catalog(*a, **k))

    assert opened == []  # nothing is read before a ticker is asked for
    assert bars(["BBB"]).rows() == [("BBB", FIRST, 20.0), ("BBB", SECOND, 21.0)]
    assert bars(iter(["CCC", "AAA", "CCC", "NONE"])).rows() == [
        ("AAA", FIRST, 10.0),
        ("CCC", FIRST, 30.0),
    ]
    assert bars(["NONE"]).is_empty() and bars([]).schema == bars(["AAA"]).schema
    assert opened == [1]
