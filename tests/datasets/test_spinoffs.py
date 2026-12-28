"""Spin-offs vendors file as splits, and exchanges of every share for new ones."""

import re
from datetime import date

import polars as pl
import pytest

from usequity.datasets.adj_factors.derive import derive, needed_sessions
from usequity.datasets.corporate_actions import number, spinoffs

OPEN = {"symbol": pl.String, "security_id": pl.String, "start_date": pl.Date, "end_date": pl.Date}


def held(*symbols):
    return pl.DataFrame([dict(symbol=s, security_id=s) for s in symbols], schema=OPEN)


def bars(*rows):
    return pl.DataFrame(rows, schema=["trade_date", "symbol", "close"], orient="row")


def split(day, symbol, old, new, source="alpaca"):
    action = "split" if new > old else "reverse_split"
    return dict(
        ex_date=day,
        symbol=symbol,
        action_type=action,
        kind=action,
        split_from=float(old),
        split_to=float(new),
        source=source,
    )


def merger(day, symbol, units, new_symbol=None, cash=None):
    return dict(
        ex_date=day,
        symbol=symbol,
        action_type="stock_merger",
        kind="stock",
        new_symbol=new_symbol or symbol,
        new_shares=units,
        cash=cash,
        source="alpaca",
    )


def test_table_is_well_formed():
    keys = [(e.ex_date, e.symbol, e.child) for e in spinoffs.DISTRIBUTIONS]
    assert len(keys) == len(set(keys)) and keys == sorted(keys)
    for item in (*spinoffs.DISTRIBUTIONS, *spinoffs.EXCHANGES):
        assert item.units > 0 and item.ex_date.weekday() < 5
        assert re.fullmatch(r"\d{10}-\d{2}-\d{6}", item.accession)
    for item in spinoffs.PAYMENTS:
        assert item.cash > 0 and item.ex_date.weekday() < 5
        assert item.accession is None or re.fullmatch(r"\d{10}-\d{2}-\d{6}", item.accession)
    for day, symbol in {k[:2] for k in keys}:
        same = [e for e in spinoffs.DISTRIBUTIONS if (e.ex_date, e.symbol) == (day, symbol)]
        assert len({e.reverse for e in same}) == 1


@pytest.mark.parametrize(
    ("day", "symbol", "child", "units", "reports", "closes"),
    [
        # Shares distributed, filed as a reverse split.
        (date(2016, 4, 4), "AWI", "AFI", 0.5, [(1, 0.5, "alpaca")], (48.1, 41.75, 12.0)),
        # The drop in value, filed as a split by both.
        (
            date(2016, 7, 5),
            "DHR",
            "FTV",
            0.5,
            [(1000, 1319, "alpaca"), (1000, 1319, "massive")],
            (102.32, 80.42, 48.6),
        ),
        # Reported by neither.
        (date(2018, 5, 1), "PNR", "NVT", 1.0, [], (67.28, 44.81, 22.72)),
    ],
)
def test_a_spin_off_replaces_the_split_a_vendor_made_of_it(
    day, symbol, child, units, reports, closes
):
    other = split(date(2016, 1, 4), "OTHER", 1, 2, "massive")
    raw = number(pl.DataFrame([other, *(split(day, symbol, a, b, s) for a, b, s in reports)]))
    actions = spinoffs.supplement(raw, held(symbol))
    ours = actions.filter(pl.col("symbol") == symbol)
    assert ours.select("action_type", "new_symbol", "new_shares", "source").rows() == [
        ("spin_off", child, units, "sec")
    ]
    assert actions.height == 2
    assert spinoffs.supplement(actions, held(symbol)).equals(actions)
    before, after, spun = closes
    factor = derive(
        actions,
        bars((date(day.year, 1, 4), symbol, before), (day, symbol, after), (day, child, spun)),
    )
    assert factor["share_factor"].to_list() == [1.0]
    assert factor["price_factor"][0] == pytest.approx(after / (after + units * spun))


def test_terms_apply_to_the_tickers_a_lake_holds():
    day = date(2016, 4, 4)
    raw = number(pl.DataFrame([split(day, "AWI", 1, 0.5)]))
    assert spinoffs.supplement(raw, held("OTHER")).equals(raw)
    # The holder of the day has no interval, only one that took the ticker later.
    later = held("AWI").with_columns(start_date=pl.lit(date(2020, 1, 1)))
    actions = spinoffs.supplement(raw, later)
    prices = bars((date(2016, 4, 1), "AWI", 48.1), (day, "AWI", 41.75), (day, "AFI", 12.0))
    factor = derive(actions, prices, later)
    assert factor["price_factor"][0] == pytest.approx(41.75 / (41.75 + 6.0))


def test_a_report_under_the_former_ticker_gives_way_too():
    day = date(2020, 4, 3)
    raw = number(pl.DataFrame([split(day, "UTX", 1, 0.5)]))
    actions = spinoffs.supplement(raw, held("RTX"))
    assert actions.select("symbol", "new_symbol", "new_shares").rows() == [
        ("RTX", "CARR", 1.0),
        ("RTX", "OTIS", 0.5),
    ]


def test_a_real_consolidation_of_the_day_stays():
    day = date(2017, 11, 2)
    raw = number(pl.DataFrame([split(day, "TWO", 2, 1, s) for s in ("alpaca", "massive")]))
    actions = spinoffs.supplement(raw, held("TWO", "GPMT"))
    assert actions.filter(pl.col("action_type") == "reverse_split").height == 2
    factor = derive(
        actions, bars((date(2017, 11, 1), "TWO", 9.84), (day, "TWO", 15.68), (day, "GPMT", 17.76))
    )
    assert factor["share_factor"].to_list() == [2.0]
    restated = 9.84 * factor["price_factor"][0]
    assert 15.68 / restated - 1 == pytest.approx((15.68 + 2 * 0.094765 * 17.76) / 19.68 - 1)


FRI, MON, TUE = date(2025, 8, 1), date(2025, 8, 4), date(2025, 8, 5)


def test_an_exchange_counts_on_the_session_that_shows_it():
    closes = bars((FRI, "UNIT", 4.91), (MON, "UNIT", 8.09), (TUE, "UNIT", 7.25))
    actions = number(pl.DataFrame([merger(MON, "UNIT", 0.6029)]))
    factor = derive(actions, closes)
    assert factor.select("ex_date", "flags").rows() == [(MON, [])]
    assert factor["share_factor"][0] == factor["price_factor"][0] == pytest.approx(1 / 0.6029)
    # Dated the day the merger closed, before the new shares traded.
    early = bars((FRI, "BCOW", 15.46), (MON, "BCOW", 15.72), (TUE, "BCOW", 11.145))
    factor = derive(number(pl.DataFrame([merger(MON, "BCOW", 1.3163)])), early)
    assert factor.select("ex_date", "flags").rows() == [(TUE, ["split_redated"])]
    needed = needed_sessions(actions, closes.select("symbol", "trade_date"))
    assert set(needed["trade_date"]) == {FRI, MON, TUE}


@pytest.mark.parametrize(
    "rows",
    [
        # The closes do not move.
        [merger(MON, "X", 0.5)],
        # Into another company, partly for cash, or one for one.
        [merger(MON, "X", 2.0, new_symbol="Y")],
        [merger(MON, "X", 2.0, cash=3.0)],
        [merger(MON, "X", 1.0)],
    ],
)
def test_other_mergers_restate_nothing(rows):
    flat = bars((FRI, "X", 10.0), (MON, "X", 10.1 if rows[0]["new_shares"] == 0.5 else 5.0))
    assert derive(number(pl.DataFrame(rows)), flat).is_empty()


def test_an_exchange_also_reported_as_a_split_counts_once():
    rows = [merger(MON, "AZN", 0.5), split(MON, "AZN", 2, 1, "massive")]
    factor = derive(
        number(pl.DataFrame(rows, infer_schema_length=None)),
        bars((FRI, "AZN", 90.0), (MON, "AZN", 182.0)),
    )
    assert factor["share_factor"].to_list() == [2.0]


def test_a_spin_off_is_priced_by_a_session_the_new_ticker_traded_in():
    # A fund took BTC, whose last holder's close was still carried without trades.
    day, later = date(2024, 7, 31), date(2024, 8, 1)
    actions = number(
        pl.DataFrame(
            [
                dict(
                    ex_date=day,
                    symbol="GBTC",
                    action_type="spin_off",
                    kind="spin_off",
                    new_symbol="BTC",
                    new_shares=1.0,
                    source="alpaca",
                )
            ]
        )
    )
    closes = bars(
        (date(2024, 7, 30), "GBTC", 58.9),
        (day, "GBTC", 52.2),
        (later, "GBTC", 51.0),
        (day, "BTC", 99.11),
        (later, "BTC", 5.7),
    ).with_columns(volume=pl.Series([10, 10, 10, 0, 10]))
    factor = derive(actions, closes)
    assert factor["price_factor"][0] == pytest.approx(52.2 / (52.2 + 5.7))


def test_a_consolidation_shows_once_the_spin_off_of_its_day_is_set_aside():
    # Honeywell 2026: one share of two, and a spin-off counted per old share.
    before, day = date(2026, 6, 26), date(2026, 6, 29)
    rows = [
        split(day, "HON", 2, 1),
        dict(
            ex_date=day,
            symbol="HON",
            action_type="spin_off",
            kind="spin_off",
            new_symbol="HONA",
            new_shares=0.5,
            source="alpaca",
        ),
    ]
    closes = bars((before, "HON", 220.0), (day, "HON", 230.0), (day, "HONA", 200.0))
    factor = derive(number(pl.DataFrame(rows, infer_schema_length=None)), closes)
    assert factor["share_factor"].to_list() == [2.0] and factor["flags"].to_list() == [[]]
    # 220 a share was 440 a new one: 230 of the parent and one spun-off share of 200.
    assert factor["price_factor"][0] == pytest.approx(2.0 * 230 / 430)


def test_payments_the_vendors_lack_become_dividends():
    paid = next(p for p in spinoffs.PAYMENTS if p.symbol == "AABA")
    keys = [(p.ex_date, p.symbol) for p in spinoffs.PAYMENTS]
    assert keys == sorted(set(keys))
    other = split(date(2016, 1, 4), "OTHER", 1, 2, "massive")
    as_merger = dict(
        ex_date=paid.ex_date,
        symbol="AABA",
        action_type="cash_merger",
        kind="cash",
        cash=paid.cash,
        source="alpaca",
    )
    raw = number(pl.DataFrame([other, as_merger], infer_schema_length=None))
    found = spinoffs.supplement(raw, held("AABA"))
    ours = found.filter(pl.col("symbol") == "AABA")
    assert ours.select("ex_date", "action_type", "cash", "source").rows()[0] == (
        paid.ex_date,
        "cash_dividend",
        paid.cash,
        "sec",
    )
    assert "cash_merger" not in ours["action_type"].to_list()
    assert spinoffs.supplement(found, held("AABA")).equals(found)
    # A vendor's own dividend of that amount is enough.
    own = number(
        pl.DataFrame(
            [other, {**as_merger, "action_type": "cash_dividend", "source": "massive"}],
            infer_schema_length=None,
        )
    )
    again = spinoffs.supplement(own, held("AABA"))
    same = again.filter(pl.col("symbol") == "AABA", pl.col("cash") == paid.cash)
    assert same["source"].to_list() == ["massive"]
