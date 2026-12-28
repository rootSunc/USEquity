"""A bar closes on the official close where one is known, keeping its last sale in ``last``."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError
from equitylake_core.lake import Lake
from equitylake_core.spec import Registry

from usequity import REGISTRY, USLake
from usequity.datasets.daily_bars import closes
from usequity.datasets.daily_bars.spec import SPEC as BARS

D1, D2 = date(2024, 1, 2), date(2024, 2, 1)


def _bars():
    return pl.DataFrame(
        {
            "trade_date": [D1, D1, D2],
            "symbol": ["AAA", "BBB", "AAA"],
            "open": [10.0, 5.0, 11.0],
            "high": [10.5, 5.5, 11.5],
            "low": [9.5, 4.5, 10.5],
            "close": [10.0, 5.0, 11.0],
            "volume": [100.0, 50.0, 100.0],
        }
    )


def _official(rows):
    return pl.DataFrame(
        rows, schema=["trade_date", "symbol", "price", "basis"], orient="row"
    ).with_columns(source=pl.lit("alpaca"))


def _lake(tmp_path, registry=REGISTRY, cls=USLake):
    try:
        return cls.init(tmp_path / "lake", registry)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))


def test_priced_prefers_the_official_close_and_keeps_the_last_sale():
    official = _official(
        [(D1, "AAA", 10.1, "official_close"), (D2, "AAA", 10.9, "closing_auction")]
    )
    out = closes.priced(_bars(), official)
    assert out.select("symbol", "close", "last", "close_basis").rows() == [
        ("AAA", 10.1, 10.0, "official_close"),
        ("BBB", 5.0, 5.0, "last_sale"),
        ("AAA", 10.9, 11.0, "closing_auction"),
    ]
    unpriced = _bars().with_columns(close=pl.lit(None, dtype=pl.Float64))
    assert closes.priced(unpriced)["close_basis"].to_list() == [None, None, None]


def test_bars_close_on_closes_already_stored_and_are_repriced_when_closes_arrive(tmp_path):
    lake = _lake(tmp_path)
    with lake.write("closes") as write:
        write.put("official_closes", _official([(D1, "AAA", 10.1, "official_close")]))
        write.commit()
    with lake.write("bars") as write:
        assert closes.put(write, lake, _bars()) == 3
        write.commit()
    assert lake.load("daily_bars")["close_basis"].to_list() == [
        "official_close",
        "last_sale",
        "last_sale",
    ]
    later = _official([(D1, "BBB", 5.2, "closing_auction")])
    with lake.write("more closes") as write:
        write.put("official_closes", later)
        assert closes.reprice(write, lake, later) == 1
        write.commit()
    stored = lake.load("daily_bars")
    assert stored.select("symbol", "close", "last", "close_basis").rows() == [
        ("AAA", 10.1, 10.0, "official_close"),
        ("BBB", 5.2, 5.0, "closing_auction"),
        ("AAA", 11.0, 11.0, "last_sale"),
    ]


def test_the_upgrade_gives_bars_stored_before_it_last_and_close_basis(tmp_path):
    old_bars = replace(
        BARS,
        columns={k: v for k, v in BARS.columns.items() if k not in ("last", "close_basis")},
        rules=(),
        prices=(),
    )
    old = Registry([old_bars if spec.name == "daily_bars" else spec for spec in REGISTRY])
    before = _lake(tmp_path, old, Lake)
    with before.write("old") as write:
        write.put("daily_bars", _bars())
        write.put("official_closes", _official([(D2, "AAA", 10.9, "official_close")]))
        write.commit()
    lake = USLake(before.root, REGISTRY)
    assert closes.owes_closes(lake)
    assert closes.migrate(lake, apply=False) == {"affected": 3, "official": 1}
    assert closes.migrate(lake, apply=True) == {"affected": 3, "official": 1}
    assert not closes.owes_closes(lake)
    assert closes.migrate(lake, apply=True) == {"affected": 0, "official": 0}
    assert lake.load("daily_bars").select("close", "last", "close_basis").rows() == [
        (10.0, 10.0, "last_sale"),
        (5.0, 5.0, "last_sale"),
        (10.9, 11.0, "official_close"),
    ]


def _traded(rows):
    """(symbol, low, high, last, volume) on one day."""
    return pl.DataFrame(
        [(D1, s, last, high, low, last, float(volume)) for s, low, high, last, volume in rows],
        schema=["trade_date", "symbol", "open", "high", "low", "close", "volume"],
        orient="row",
    )


OUTLYING = [
    # Sabre 2020-03-20: an official close no trade of the day came near.
    ("SABR", 3.31, 4.40, 3.36, 11_000_000),
    # Within a fifth of the range, a stray lot, and no trade at all: the official close stands.
    ("NEAR", 10.0, 10.5, 10.2, 1_000_000),
    ("ODDW", 0.15, 0.15, 0.15, 163),
    ("IDLE", 5.0, 5.0, 5.0, 0),
]
REPORTED = {"SABR": 0.50, "NEAR": 8.6, "ODDW": 0.10, "IDLE": 9.0}


def test_an_official_close_far_outside_the_days_trades_is_not_the_close():
    official = _official([(D1, s, p, "official_close") for s, p in REPORTED.items()])
    out = closes.priced(_traded(OUTLYING), official)
    assert dict(out.select("symbol", "close").rows()) == {**REPORTED, "SABR": 3.36}
    assert out.filter(pl.col("symbol") == "SABR")["close_basis"].to_list() == ["last_sale"]


def test_the_upgrade_puts_the_last_sale_back_in_stored_bars(tmp_path):
    lake = _lake(tmp_path)
    stored = _traded(OUTLYING).with_columns(
        last=pl.col("close"),
        close=pl.col("symbol").replace_strict(REPORTED),
        close_basis=pl.lit("official_close"),
    )
    with lake.write("before") as write:
        write.put("daily_bars", stored)
        write.commit()
    assert closes.repair_outliers(lake, apply=False) == {"affected": 1}
    assert closes.repair_outliers(lake, apply=True) == {"affected": 1}
    assert closes.repair_outliers(lake, apply=True) == {"affected": 0}
    after = dict(lake.load("daily_bars").select("symbol", "close").rows())
    assert after == {**REPORTED, "SABR": 3.36}
