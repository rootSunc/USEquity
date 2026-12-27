"""Corporate actions and the adjustment factors read off them."""

from __future__ import annotations

import json
from datetime import date

import polars as pl
import pytest
from equitylake_core import adjust
from equitylake_core.extensions import ExtensionUnavailableError

from usequity import REGISTRY, USLake
from usequity.datasets.adj_factors import derive
from usequity.datasets.corporate_actions import tickers_on
from usequity.datasets.corporate_actions.alpaca import parse_actions
from usequity.datasets.corporate_actions.massive import parse_dividends, parse_splits
from usequity.datasets.corporate_actions.source import SCHEMA, merge, number, reconcile
from usequity.datasets.daily_bars.spec import SPEC as BARS
from usequity.datasets.returns.derive import chain
from usequity.query.adjust import SplitAdjustment
from usequity.query.identity import attach

HISTORY = pl.DataFrame(
    {
        "symbol": ["ANTM", "ELV", "FB", "META", "FB"],
        "start_date": [
            date(1970, 1, 1),
            date(2022, 6, 28),
            date(1970, 1, 1),
            date(2022, 6, 9),
            date(2022, 6, 9),
        ],
        "end_date": [date(2022, 6, 27), None, date(2022, 6, 8), None, None],
        "security_id": ["S1", "S1", "S2", "S2", "S3"],
        "basis": ["name_change"] * 5,
    }
)


def test_an_event_is_rewritten_to_the_ticker_of_its_day():
    events = pl.DataFrame(
        {
            "vendor_symbol": ["ELV", "ELV", "FB", "META", "AAPL"],
            "ex_date": [
                date(2005, 6, 1),
                date(2023, 1, 1),
                date(2026, 1, 1),
                date(2024, 3, 1),
                date(2020, 8, 31),
            ],
        }
    )
    mapped = tickers_on(HISTORY, events)
    assert mapped["symbol"].to_list() == ["ANTM", "ELV", "FB", "META", "AAPL"]


def test_pages_parse_and_a_split_with_no_ratio_is_dropped():
    splits = parse_splits(
        json.dumps(
            {
                "results": [
                    {
                        "ticker": "AAPL",
                        "execution_date": "2020-08-31",
                        "split_from": 1,
                        "split_to": 4,
                        "id": "s1",
                    },
                    {
                        "ticker": "BAD",
                        "execution_date": "2020-01-01",
                        "split_from": None,
                        "split_to": 2,
                        "id": "s2",
                    },
                ]
            }
        ).encode()
    )
    assert splits["vendor_symbol"].to_list() == ["AAPL", "BAD"]
    dividends = parse_dividends(
        json.dumps(
            {
                "results": [
                    {
                        "ticker": "AAPL",
                        "ex_dividend_date": "2020-11-06",
                        "cash_amount": 0.205,
                        "currency": "USD",
                        "dividend_type": "CD",
                        "id": "d1",
                    }
                ]
            }
        ).encode()
    )
    assert dividends.select("vendor_symbol", "cash", "kind").rows() == [("AAPL", 0.205, "CD")]
    assert parse_splits(b'{"results": []}').is_empty()


def _frame(data: dict) -> pl.DataFrame:
    """Rows of corporate_actions; a column left out is null."""
    frame = pl.DataFrame(data)
    missing = [pl.lit(None).alias(name) for name in SCHEMA if name not in frame.columns]
    return frame.with_columns(missing).select(list(SCHEMA)).cast(SCHEMA)  # type: ignore[arg-type]


def _actions():
    return _frame(
        {
            "ex_date": [date(2020, 8, 31), date(2020, 11, 6), date(2020, 11, 6)],
            "symbol": ["A", "A", "A"],
            "action_type": ["split", "cash_dividend", "cash_dividend"],
            "seq": [0, 0, 1],
            "split_from": [1.0, None, None],
            "split_to": [4.0, None, None],
            "cash": [None, 0.5, 0.5],
            "currency": [None, "USD", "USD"],
            "kind": ["split", "regular", "regular"],
            "source": ["massive"] * 3,
        },
    )


def _bars():
    return pl.DataFrame(
        {
            "symbol": ["A", "A", "A", "A"],
            "trade_date": [
                date(2020, 8, 28),
                date(2020, 8, 31),
                date(2020, 11, 5),
                date(2020, 11, 6),
            ],
            "close": [400.0, 100.0, 118.0, 117.0],
        }
    )


def test_a_factor_row_is_its_own_days_multiplier():
    factors = derive(_actions(), _bars())
    assert factors.select(
        "ex_date", "price_factor", "share_factor", "dividend_factor", "flags"
    ).rows() == [
        (date(2020, 8, 31), 0.25, 0.25, 1.0, []),
        (date(2020, 11, 6), 1.0, 1.0, 117 / 118, []),
    ]


def _renamed():
    """S2 trades as FB, then as META, and splits 1:2 as META; S3 takes over FB."""
    actions = _frame(
        {
            "ex_date": [date(2022, 6, 9), date(2022, 6, 10), date(2024, 1, 2)],
            "symbol": ["META", "FB", "META"],
            "action_type": ["cash_dividend", "cash_dividend", "split"],
            "seq": [0, 0, 0],
            "split_from": [None, None, 1.0],
            "split_to": [None, None, 2.0],
            "cash": [1.0, 1.0, None],
            "currency": ["USD", "USD", None],
            "kind": ["regular", "regular", "split"],
            "source": ["massive"] * 3,
        },
    )
    bars = pl.DataFrame(
        {
            "symbol": ["FB", "META", "FB", "META"],
            "trade_date": [date(2022, 6, 8), date(2022, 6, 9), date(2022, 6, 10), date(2024, 1, 2)],
            "close": [100.0, 99.0, 40.0, 50.0],
            "volume": [10.0, 10.0, 10.0, 20.0],
        }
    )
    return actions, bars


NO_HISTORY = HISTORY.clear()


def _adjusted(bars, factors, mode, history=HISTORY):
    """*bars* read with *mode* through the core, from these factor rows."""
    tables = {"adj_factors": factors, "security_attributes": history}
    return adjust.apply(
        bars,
        SplitAdjustment(),
        mode,
        prices=BARS.prices,
        time="trade_date",
        start=None,
        end=None,
        read=lambda name, **options: tables[name],
    )


def test_the_prior_close_is_the_securitys_across_a_rename_and_not_a_reused_tickers():
    actions, bars = _renamed()
    factors = derive(actions, bars, HISTORY)
    assert factors.select("ex_date", "symbol", "dividend_factor", "flags").rows() == [
        (date(2022, 6, 9), "META", 0.99, []),
        (date(2022, 6, 10), "FB", 1.0, ["missing_prior_close"]),
        (date(2024, 1, 2), "META", 1.0, []),
    ]


def test_adjustment_follows_the_security_through_a_rename_and_leaves_a_reused_ticker():
    actions, bars = _renamed()
    factors = derive(actions, bars, HISTORY)
    owned = attach(bars, HISTORY, "trade_date")
    qfq = _adjusted(owned, factors, "qfq")
    assert qfq.select(owned.columns).equals(owned)
    assert qfq["adj_close"].to_list() == pytest.approx([50.0, 49.5, 40.0, 50.0])
    assert qfq["adj_volume"].to_list() == pytest.approx([20.0, 20.0, 10.0, 20.0])
    # On the first bar's scale: S2 starts at FB's 100 and gains the 1% dividend.
    total = _adjusted(owned, factors, "total_return")
    assert total["adj_close"].to_list() == pytest.approx([100.0, 100.0, 40.0, 100.0 / 0.99])


def test_a_declared_dividend_after_the_last_session_is_left_out():
    future = _actions().with_columns(
        pl.when(pl.col("action_type") == "cash_dividend")
        .then(pl.lit(date(2020, 11, 9)))
        .otherwise(pl.col("ex_date"))
        .alias("ex_date")
    )
    assert derive(future, _bars())["ex_date"].to_list() == [date(2020, 8, 31)]


def test_a_dividend_without_a_prior_close_is_flagged_and_not_applied():
    actions = pl.DataFrame(
        {
            "ex_date": [date(2020, 11, 6)],
            "symbol": ["B"],
            "action_type": ["cash_dividend"],
            "cash": [1.0],
            "currency": ["USD"],
        }
    )
    # B is held, but its first bar comes after the ex-date.
    later = pl.DataFrame({"symbol": ["B"], "trade_date": [date(2020, 11, 9)], "close": [10.0]})
    factors = derive(actions, pl.concat([_bars(), later], how="diagonal_relaxed"))
    assert factors["flags"].to_list() == [["missing_prior_close"]]
    assert factors["dividend_factor"].to_list() == [1.0]


def test_a_ticker_with_no_bars_gets_no_factor():
    actions = pl.DataFrame(
        {
            "ex_date": [date(2020, 11, 6)],
            "symbol": ["FUNDX"],
            "action_type": ["cash_dividend"],
            "cash": [1.0],
            "currency": ["USD"],
        }
    )
    assert derive(actions, _bars()).is_empty()


def test_adjustment_scales_prices_before_the_ex_date_and_volume_the_other_way():
    factors = derive(_actions(), _bars())
    bars = _bars().with_columns(volume=pl.lit(100.0))
    ratio = 117 / 118
    qfq = _adjusted(bars, factors, "qfq", NO_HISTORY)
    assert qfq["adj_close"].to_list() == pytest.approx([100.0, 100.0, 118.0, 117.0])
    assert qfq["adj_volume"].to_list() == pytest.approx([400.0, 100.0, 100.0, 100.0])
    hfq = _adjusted(bars, factors, "hfq", NO_HISTORY)
    assert hfq["adj_close"].to_list() == pytest.approx([400.0, 400.0, 472.0, 468.0])
    assert hfq["adj_volume"].to_list() == pytest.approx([100.0, 25.0, 25.0, 25.0])
    total = _adjusted(bars, factors, "total_return", NO_HISTORY)
    assert total["adj_close"].to_list() == pytest.approx([400.0, 400.0, 472.0, 468.0 / ratio])


def test_numbering_counts_only_events_that_share_a_key():
    numbered = number(
        pl.DataFrame(
            {
                "ex_date": [date(2020, 11, 6), date(2020, 11, 6)],
                "symbol": ["A", "A"],
                "action_type": ["cash_dividend", "cash_dividend"],
                "split_from": [None, None],
                "split_to": [None, None],
                "cash": [0.5, 0.5],
                "currency": ["USD", "USD"],
                "kind": ["CD", "SC"],
                "action_id": ["b", "a"],
            }
        )
    )
    assert numbered["seq"].to_list() == [0, 1]
    assert numbered.sort("seq")["kind"].to_list() == ["SC", "CD"]


@pytest.fixture
def lake(tmp_path):
    try:
        lake = USLake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))
    factors = derive(_actions(), _bars())
    bars = _bars().with_columns(pl.lit(100.0).alias("volume"))
    with lake.write("seed") as write:
        write.replace(
            "security_attributes",
            HISTORY.select("symbol", "start_date", "end_date", "security_id", "basis"),
        )
        write.put("daily_bars", bars)
        write.replace("adj_factors", factors)
        write.commit()
    return lake


def test_load_adjusts_daily_bars_and_refuses_it_for_anything_else(lake):
    adjusted = lake.load(
        "daily_bars", symbols=["A"], adjust="qfq", columns=["trade_date", "close", "volume"]
    )
    assert adjusted["close"].to_list() == pytest.approx([400.0, 100.0, 118.0, 117.0])
    assert adjusted["adj_close"].to_list() == pytest.approx([100.0, 100.0, 118.0, 117.0])
    assert adjusted.columns[-1] == "security_id"
    with pytest.raises(ValueError, match="has no adjustment"):
        lake.load("trading_calendar", adjust="qfq")
    bare = USLake(lake.root, REGISTRY)
    with bare.write("drop") as write:
        write.replace("adj_factors", derive(pl.DataFrame({"action_type": []}), _bars()))
        write.commit()
    with pytest.raises(ValueError, match="no adjustment factors"):
        bare.load("daily_bars", adjust="total_return")


def test_a_spin_off_replaces_the_split_massive_restates_it_as():
    events = _frame(
        {
            "ex_date": [date(2023, 1, 4), date(2023, 1, 4), date(2021, 8, 2)],
            "symbol": ["GE", "GE", "GE"],
            "action_type": ["split", "spin_off", "reverse_split"],
            "split_from": [1000.0, None, 8.0],
            "split_to": [1281.0, None, 1.0],
            "new_symbol": [None, "GEHC", None],
            "new_shares": [None, 1 / 3, None],
            "kind": ["split", "spin_off", "reverse_split"],
            "source": ["massive", "alpaca", "massive"],
        }
    )
    kept = number(events)
    assert kept.select("ex_date", "action_type", "source").rows() == [
        (date(2021, 8, 2), "reverse_split", "massive"),
        (date(2023, 1, 4), "spin_off", "alpaca"),
    ]


def test_a_spin_off_moves_only_the_price_factor_by_the_parents_share_of_the_value():
    actions = _frame(
        {
            "ex_date": [date(2023, 1, 4), date(2023, 1, 4)],
            "symbol": ["P", "Q"],
            "action_type": ["spin_off", "spin_off"],
            "new_symbol": ["N", "GONE"],
            "new_shares": [0.5, 1.0],
            "kind": ["spin_off", "spin_off"],
            "source": ["alpaca", "alpaca"],
        }
    )
    bars = pl.DataFrame(
        {
            "symbol": ["P", "P", "N", "Q", "Q"],
            "trade_date": [
                date(2023, 1, 3),
                date(2023, 1, 4),
                date(2023, 1, 5),
                date(2023, 1, 3),
                date(2023, 1, 4),
            ],
            "close": [100.0, 90.0, 20.0, 50.0, 49.0],
        }
    )
    factors = derive(actions, bars)
    assert factors.select(
        "symbol", "price_factor", "share_factor", "dividend_factor", "flags"
    ).rows() == [
        ("P", 90 / (90 + 0.5 * 20), 1.0, 1.0, []),
        ("Q", 1.0, 1.0, 1.0, ["missing_spin_off_price"]),
    ]


def test_alpaca_actions_parse_into_the_lakes_classes():
    body = json.dumps(
        {
            "corporate_actions": {
                "spin_offs": [
                    {
                        "source_symbol": "MMM",
                        "new_symbol": "SOLV",
                        "ex_date": "2024-04-01",
                        "source_rate": 4,
                        "new_rate": 1,
                        "id": "s",
                    },
                    {
                        "source_symbol": "X",
                        "new_symbol": "Y",
                        "ex_date": "2024-04-01",
                        "source_rate": 0,
                        "new_rate": 1,
                    },
                ],
                "reverse_splits": [
                    {"symbol": "R", "ex_date": "2024-05-01", "old_rate": 10, "new_rate": 1}
                ],
                "stock_dividends": [{"symbol": "D", "ex_date": "2024-05-02", "rate": 1.05}],
                "cash_mergers": [
                    {"acquiree_symbol": "C", "effective_date": "2024-06-03", "rate": 11.5}
                ],
                "stock_and_cash_mergers": [
                    {
                        "acquiree_symbol": "T",
                        "acquiree_rate": 1,
                        "acquirer_symbol": "A",
                        "acquirer_rate": 0.7,
                        "cash_rate": 2.5,
                        "effective_date": "2024-06-04",
                    }
                ],
                "rights_distributions": [
                    {
                        "source_symbol": "L",
                        "new_symbol": "LR",
                        "rate": 0.25,
                        "ex_date": "2024-06-05",
                    }
                ],
                "worthless_removals": [{"symbol": "W", "process_date": "2024-06-06"}],
                "name_changes": [{"old_symbol": "O", "new_symbol": "N"}],
            }
        }
    ).encode()
    assert parse_actions(body).select(
        "symbol",
        "action_type",
        "split_from",
        "split_to",
        "cash",
        "new_symbol",
        "new_shares",
        "kind",
    ).rows() == [
        ("R", "reverse_split", 10.0, 1.0, None, None, None, "reverse_split"),
        ("D", "stock_dividend", 1.0, 1.05, None, None, None, "stock_dividend"),
        ("MMM", "spin_off", None, None, None, "SOLV", 0.25, "spin_off"),
        ("L", "rights", None, None, None, "LR", 0.25, "rights"),
        ("C", "cash_merger", None, None, 11.5, None, None, "cash"),
        ("T", "stock_merger", None, None, 2.5, "A", 0.7, "stock_and_cash"),
        ("W", "worthless", None, None, None, None, None, "worthless"),
    ]


def _shares(rows: list[tuple]) -> pl.DataFrame:
    """Split-family rows: (ex_date, symbol, action, split_from, split_to, source)."""
    return _frame(
        {
            "ex_date": [row[0] for row in rows],
            "symbol": [row[1] for row in rows],
            "action_type": [row[2] for row in rows],
            "seq": [0] * len(rows),
            "split_from": [row[3] for row in rows],
            "split_to": [row[4] for row in rows],
            "kind": [row[2] for row in rows],
            "source": [row[5] for row in rows],
        }
    )


def test_reconcile_pairs_the_two_sources_splits():
    events = _shares(
        [
            (date(2024, 5, 1), "R", "reverse_split", 10.0, 1.0, "massive"),
            (date(2024, 5, 2), "R", "reverse_split", 10.0, 1.0, "alpaca"),
            (date(2024, 5, 1), "D", "split", 100.0, 105.0, "massive"),
            (date(2024, 5, 1), "D", "stock_dividend", 1.0, 1.05, "alpaca"),
            (date(2024, 5, 1), "X", "reverse_split", 20.0, 1.0, "massive"),
            (date(2024, 5, 3), "X", "reverse_split", 25.0, 1.0, "alpaca"),
            (date(2024, 5, 1), "M", "split", 1.0, 2.0, "massive"),
            (date(2024, 5, 1), "A", "reverse_split", 8.0, 1.0, "alpaca"),
            (date(2015, 5, 1), "OLD", "split", 1.0, 2.0, "massive"),
        ]
    )
    checked = reconcile(events)
    assert checked.select("symbol", "source", "action_type", "cross_check").sort(
        "symbol", "source"
    ).rows() == [
        ("A", "alpaca", "reverse_split", "alpaca_only"),
        ("D", "alpaca", "stock_dividend", "both"),
        ("D", "massive", "stock_dividend", "both"),
        ("M", "massive", "split", "unconfirmed"),
        ("OLD", "massive", "split", None),
        ("R", "alpaca", "reverse_split", "both"),
        ("R", "massive", "reverse_split", "both"),
        ("X", "alpaca", "reverse_split", "ratio_differs"),
        ("X", "massive", "reverse_split", "ratio_differs"),
    ]
    assert reconcile(checked).equals(checked)
    # Without Alpaca's split-family rows there is nothing to check against.
    alone = reconcile(events.filter(pl.col("source") == "massive"))
    assert alone["cross_check"].is_null().all()
    assert "stock_dividend" not in alone["action_type"].to_list()


def test_merge_keeps_each_sources_rows_before_its_own_window():
    stored = number(
        _shares(
            [
                (date(2020, 3, 2), "R", "reverse_split", 10.0, 1.0, "massive"),
                (date(2024, 3, 2), "M", "split", 1.0, 2.0, "massive"),
                (date(2024, 3, 2), "G", "split", 1.0, 2.0, "alpaca"),
            ]
        )
    )
    fresh = number(
        _shares(
            [
                (date(2020, 3, 2), "R", "reverse_split", 10.0, 1.0, "alpaca"),
                (date(2024, 3, 2), "M", "split", 1.0, 2.0, "massive"),
            ]
        )
    )
    merged = merge(stored, fresh, date(2024, 1, 1), alpaca_since=date(2016, 1, 1))
    # G went with Alpaca's window; M is after Alpaca's last row, so unchecked.
    assert merged.select("symbol", "source", "cross_check").sort("symbol", "source").rows() == [
        ("M", "massive", None),
        ("R", "alpaca", "both"),
        ("R", "massive", "both"),
    ]


def _split_prices(symbol: str, before: float, on: float) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "symbol": [symbol, symbol],
            "trade_date": [date(2024, 4, 30), date(2024, 5, 1)],
            "close": [before, on],
        }
    )


def test_an_alpaca_only_split_counts_when_the_prices_show_it():
    actions = reconcile(
        _shares(
            [
                (date(2024, 5, 1), "SEEN", "reverse_split", 10.0, 1.0, "alpaca"),
                (date(2024, 5, 1), "NOT", "reverse_split", 10.0, 1.0, "alpaca"),
                (date(2024, 5, 1), "SMALL", "stock_dividend", 1.0, 1.05, "alpaca"),
                (date(2024, 5, 1), "FLAT", "reverse_split", 10.0, 1.0, "massive"),
            ]
        )
    )
    bars = pl.concat(
        [
            _split_prices("SEEN", 1.0, 9.5),
            _split_prices("NOT", 1.0, 1.1),
            _split_prices("SMALL", 10.0, 9.6),
            _split_prices("FLAT", 1.0, 1.0),
        ]
    )
    factors = derive(actions, bars)
    assert factors.select("symbol", "price_factor", "share_factor", "flags").sort(
        "symbol"
    ).rows() == [
        ("FLAT", 1.0, 1.0, ["split_not_in_prices"]),
        ("SEEN", 10.0, 10.0, []),
        ("SMALL", pytest.approx(1 / 1.05), pytest.approx(1 / 1.05), []),
    ]


def test_a_split_the_prices_do_not_show_stays_out_of_the_returns():
    # TotalEnergies' 2016 scrip dividend reached Massive as a 1:74 split; the close barely moved.
    actions = reconcile(_shares([(date(2024, 5, 1), "SCRIP", "split", 1.0, 74.28833, "massive")]))
    bars = _split_prices("SCRIP", 47.14, 47.59)
    factors = derive(actions, bars)
    assert factors.select("symbol", "price_factor", "share_factor", "flags").rows() == [
        ("SCRIP", 1.0, 1.0, ["split_not_in_prices"])
    ]
    history = pl.DataFrame(
        schema={
            "symbol": pl.String,
            "start_date": pl.Date,
            "end_date": pl.Date,
            "security_id": pl.String,
        }
    )
    found = chain(bars, factors, history)
    assert found["ret"].to_list()[1] == pytest.approx(47.59 / 47.14 - 1)


def test_reverse_reports_across_a_rename_are_one_price_and_share_step():
    day = date(2024, 5, 1)
    events = number(
        _shares(
            [
                (day, "NEW", "reverse_split", 100.0, 1.0, "massive"),
                (day, "OLD", "reverse_split", 100.0, 1.0, "alpaca"),
            ]
        )
    )
    history = pl.DataFrame(
        {
            "symbol": ["OLD", "NEW"],
            "security_id": ["S", "S"],
            "start_date": [None, day],
            "end_date": [date(2024, 4, 30), None],
        }
    )
    bars = _split_prices("NEW", 0.5, 48.0).with_columns(symbol=pl.Series(["OLD", "NEW"]))
    factors = derive(events, bars, history)
    assert factors.select("symbol", "ex_date", "share_factor", "price_factor").rows() == [
        ("NEW", day, 100.0, 100.0)
    ]
    assert chain(bars, factors, history).sort("trade_date")["retx"][1] == pytest.approx(-0.04)


def test_matching_reverse_ratios_on_nearby_dates_follow_the_observed_session_once():
    day, later = date(2024, 5, 1), date(2024, 5, 3)
    events = number(
        _shares(
            [
                (day, "EARLY", "reverse_split", 32.0, 1.0, "alpaca"),
                (later, "EARLY", "reverse_split", 32.0, 1.0, "massive"),
                (day, "LATE", "reverse_split", 10.0, 1.0, "massive"),
                (later, "LATE", "reverse_split", 10.0, 1.0, "massive"),
                (later, "LATE", "reverse_split", 10.0, 1.0, "alpaca"),
            ]
        )
    )
    bars = pl.DataFrame(
        {
            "symbol": ["EARLY"] * 3 + ["LATE"] * 3,
            "trade_date": [date(2024, 4, 30), day, later] * 2,
            "close": [0.735, 22.92, 23.534, 1.0, 1.0, 10.1],
        }
    )
    counted = derive(events, bars).filter(pl.col("share_factor") != 1)
    assert counted.select("symbol", "ex_date", "share_factor").sort("symbol").rows() == [
        ("EARLY", day, 32.0),
        ("LATE", later, 10.0),
    ]


def test_reverse_ratios_in_different_units_and_conflicting_legs_do_not_multiply():
    day = date(2024, 5, 1)
    events = number(
        _shares(
            [
                (day, "SPEX", "reverse_split", 17.0, 4.0, "massive"),
                (day, "SPEX", "reverse_split", 4.25, 1.0, "massive"),
                (day, "QNTM", "reverse_split", 65.0, 1.0, "massive"),
                (day, "QNTM", "reverse_split", 65.0, 1.0, "alpaca"),
                (day, "QNTM", "split", 1.0, 20.0, "massive"),
                (date(2020, 5, 29), "AYRO", "reverse_split", 10.0, 1.0, "massive"),
                (date(2020, 5, 29), "AYRO", "reverse_split", 5.0, 1.0, "massive"),
            ]
        )
    )
    bars = pl.concat(
        [
            _split_prices("SPEX", 1.0, 3.65),
            _split_prices("QNTM", 1.0, 47.4),
            _split_prices("AYRO", 0.778, 3.05).with_columns(
                trade_date=pl.Series([date(2020, 5, 28), date(2020, 5, 29)])
            ),
        ]
    )
    assert derive(events, bars).select("symbol", "share_factor").sort("symbol").rows() == [
        ("AYRO", 5.0),
        ("QNTM", 65.0),
        ("SPEX", 4.25),
    ]


def test_unpriced_reverse_split_cannot_leak_to_the_new_owner_of_a_ticker():
    day = date(2024, 5, 1)
    history = pl.DataFrame(
        {
            "symbol": ["OLD", "OLD", "NEW"],
            "security_id": ["A", "B", "A"],
            "start_date": [None, day, day],
            "end_date": [date(2024, 4, 30), None, None],
        }
    )
    actions = number(_shares([(day, "OLD", "reverse_split", 200.0, 1.0, "massive")]))
    assert derive(actions, _split_prices("OLD", 1.0, 1.0), history).is_empty()


def test_archive_replay_keeps_full_pages_drops_withdrawals_and_is_idempotent(lake):
    from datetime import UTC, datetime

    from equitylake_core.raw import RawArchive

    from usequity.maintenance.repair import reverse_split_history

    day = date(2019, 2, 6)
    archive = RawArchive(lake.root)

    def capture(i, key, rows, more=False, status=200):
        body = {
            "results": [
                {
                    "id": name,
                    "ticker": name,
                    "execution_date": d,
                    "split_from": 10.0,
                    "split_to": 1.0,
                }
                for name, d in rows
            ]
        }
        if more:
            body["next_url"] = "https://example.org/next"
        archive.put(
            "massive",
            "splits/" + key,
            "https://example.org/splits",
            {},
            status,
            json.dumps(body).encode(),
            fetched_at=datetime(2026, 1, 1, 0, i, tzinfo=UTC),
        )

    capture(1, "all", [("INTERRUPTED", "2019-02-06")], True)
    capture(2, "all#2", [], status=429)
    capture(3, "all#3", [("PARTIAL", "2019-02-06")])
    before = date(2025, 1, 1)
    with pytest.raises(ValueError, match="no complete"):
        reverse_split_history(lake, before=before)
    capture(4, "all", [("PULM", "2019-02-06"), ("ELV", "2019-02-06")], True)
    capture(5, "all#2", [("WITHDRAWN", "2024-12-01"), ("FUTURE", "2025-01-01")])
    capture(6, "2024-12-01", [("FUTURE", "2025-01-01")])
    capture(7, "all", [("TRUNCATED", "2019-02-06")], True)
    stored = number(
        _shares(
            [
                (day, "PULM", "reverse_split", 10.0, 1.0, "alpaca"),
                (before, "LATE", "reverse_split", 5.0, 1.0, "massive"),
                (day, "OTHER", "split", 1.0, 2.0, "massive"),
            ]
        )
    )
    with lake.write() as write:
        assert write.replace("corporate_actions", stored) == 3
        write.commit()
    snap = lake.snapshot()
    proposed = reverse_split_history(lake, before=before)
    assert lake.snapshot() == snap
    assert sorted(proposed["symbol"]) == ["ANTM", "LATE", "OTHER", "PULM", "PULM"]
    assert proposed.filter(pl.col("symbol") == "PULM")["cross_check"].to_list() == ["both", "both"]
    bars = pl.DataFrame(
        {"symbol": ["PULM", "PULM"], "trade_date": [date(2019, 2, 5), day], "close": [0.1431, 1.48]}
    )
    factors = derive(proposed, bars, HISTORY)
    assert factors["share_factor"].to_list() == [10.0]
    assert chain(bars, factors, HISTORY).sort("trade_date")["retx"][1] == pytest.approx(
        1.48 / 1.431 - 1
    )
    with lake.write() as write:
        write.replace("corporate_actions", proposed)
        write.commit()
    assert (
        reverse_split_history(lake, before=before)
        .sort("symbol", "seq")
        .equals(proposed.sort("symbol", "seq"))
    )
