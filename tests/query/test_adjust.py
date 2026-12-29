"""Adjusted reads: the core applies this market's split and dividend factors by security."""

from __future__ import annotations

from datetime import date

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError

from usequity import REGISTRY, USLake
from usequity.steps.derivations import DERIVATIONS

D1, D2, D3 = date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4)


@pytest.fixture
def lake(tmp_path):
    """One security that traded as OLD, then as NEW from D3, splitting 2:1 that day."""
    try:
        made = USLake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))
    with made.write("seed") as write:
        write.put(
            "security_attributes",
            pl.DataFrame(
                {
                    "symbol": ["OLD", "NEW"],
                    "start_date": [D1, D3],
                    "end_date": [D2, None],
                    "security_id": ["S1", "S1"],
                    "basis": ["directory", "directory"],
                }
            ),
        )
        write.put(
            "daily_bars",
            pl.DataFrame(
                {
                    "trade_date": [D1, D2, D3],
                    "symbol": ["OLD", "OLD", "NEW"],
                    "close": [10.0, 10.0, 5.0],
                    "volume": [100.0, 100.0, 200.0],
                }
            ),
        )
        write.put(
            "adj_factors",
            pl.DataFrame(
                {
                    "ex_date": [D2, D3],
                    "symbol": ["OLD", "NEW"],
                    "price_factor": [1.0, 0.5],
                    "share_factor": [1.0, 0.5],
                    "dividend_factor": [0.9, 1.0],
                    "flags": [[], []],
                },
                schema_overrides={"flags": pl.List(pl.String)},
            ),
        )
        write.commit()
    return made


def test_qfq_restates_earlier_tickers_on_todays_scale(lake):
    out = lake.load("daily_bars", adjust="qfq")
    assert out["close"].to_list() == [10.0, 10.0, 5.0]
    assert out["adj_close"].to_list() == [5.0, 5.0, 5.0]
    assert out["adj_volume"].to_list() == [200.0, 200.0, 200.0]
    assert out["adj_is_exact"].to_list() == [True, True, True]
    assert {"adj_open", "adj_last", "adj_vwap"} <= set(out.columns)
    assert out.columns[-1] == "security_id"


def test_qfq_anchors_on_the_last_bar_of_the_read(lake):
    out = lake.load("daily_bars", adjust="qfq", end=D2)
    assert out["adj_close"].to_list() == [10.0, 10.0]


def test_hfq_keeps_the_first_bars_scale(lake):
    out = lake.load("daily_bars", adjust="hfq", symbols=["NEW"], columns=["trade_date", "close"])
    assert out.columns == [
        "trade_date",
        "close",
        "adj_is_exact",
        "adj_open",
        "adj_high",
        "adj_low",
        "adj_close",
        "adj_last",
        "adj_vwap",
        "adj_volume",
        "security_id",
    ]
    assert out["adj_close"].to_list() == [10.0, 10.0, 10.0]
    assert out["adj_volume"].to_list() == [100.0, 100.0, 100.0]


def test_total_return_reinvests_dividends_from_the_first_bar(lake):
    out = lake.load("daily_bars", adjust="total_return")
    assert out["adj_close"].to_list() == pytest.approx([10.0, 10.0 / 0.9, 10.0 / 0.9])
    assert out["adj_volume"].to_list() == [100.0, 100.0, 100.0]


def test_english_adjust_aliases_match_canonical_modes(lake):
    qfq = lake.load("daily_bars", adjust="qfq")
    hfq = lake.load("daily_bars", adjust="hfq")
    assert lake.load("daily_bars", adjust="split").equals(qfq)
    assert lake.load("daily_bars", adjust="forward").equals(qfq)
    assert lake.load("daily_bars", adjust="backward").equals(hfq)
    assert lake.load("daily_bars", adjust="split_only").equals(hfq)
    projected, receipt = lake.load_with_receipt(
        "daily_bars", columns=["security_id", "close"], adjust="split_only"
    )
    assert receipt.options["adjust"] == "split_only"
    assert projected.columns[:2] == ["security_id", "close"]
    assert projected["adj_close"].equals(hfq["adj_close"])

    frame_alias, receipt_alias = lake.load_with_receipt("daily_bars", adjust="split", end=D2)
    frame_canon, receipt_canon = lake.load_with_receipt("daily_bars", adjust="qfq", end=D2)
    assert frame_alias.equals(frame_canon)
    assert receipt_alias.same_rows(receipt_canon)
    assert receipt_alias.options == {"adjust": "qfq", "end": D2}


def test_only_datasets_with_prices_adjust(lake):
    with pytest.raises(ValueError, match="has no adjustment"):
        lake.load("adj_factors", adjust="hfq")
    with pytest.raises(ValueError, match="unsupported adjust type"):
        lake.load("daily_bars", adjust="bogus")


def test_the_sql_macros_return_what_load_does(lake):
    from usequity.query.sql import views

    quoted = lambda day: "NULL" if day is None else f"'{day}'"  # noqa: E731
    order = ["symbol", "trade_date"]
    windows = [(None, None, None), (None, D2, None), (D2, D3, None), (None, None, ["NEW"])]
    with views(lake) as found:
        for mode in ("hfq", "qfq", "total_return", "split_only"):
            for start, end, symbols in windows:
                loaded = lake.load("daily_bars", adjust=mode, start=start, end=end, symbols=symbols)
                given = f", symbols := {symbols!r}" if symbols else ""
                made = found.frame(
                    f"SELECT * FROM daily_bars_{mode}({quoted(start)}, {quoted(end)}{given})"
                )
                assert made.select(loaded.columns).sort(order).equals(loaded.sort(order)), (
                    mode,
                    start,
                    end,
                    symbols,
                )


def test_a_receipt_names_what_a_read_was_made_from(lake):
    frame, receipt = lake.load_with_receipt("daily_bars", adjust="qfq", end=D2)
    assert frame.equals(lake.load("daily_bars", adjust="qfq", end=D2))
    assert set(receipt.inputs) == {"daily_bars", "security_attributes", "adj_factors"}
    assert all(receipt.inputs.values()) and receipt.rules == {
        "adj_factors": DERIVATIONS["adj_factors"].version
    }
    assert receipt.options == {"adjust": "qfq", "end": D2}
    with lake.write("unrelated") as write:
        write.put("trading_calendar", pl.DataFrame({"trade_date": [D1]}))
        write.commit()
    _, later = lake.load_with_receipt("daily_bars", adjust="qfq", end=D2)
    assert later.snapshot > receipt.snapshot and later.same_rows(receipt)
    with lake.write("more") as write:
        write.put(
            "daily_bars", pl.DataFrame({"trade_date": [D2], "symbol": ["OLD"], "close": [9.0]})
        )
        write.commit()
    assert not lake.load_with_receipt("daily_bars", adjust="qfq", end=D2)[1].same_rows(receipt)
