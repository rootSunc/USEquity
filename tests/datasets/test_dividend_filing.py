"""Whose a dividend is when its ticker was reused."""

import json
from datetime import date

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError
from equitylake_core.source import FetchError, Request

from usequity import REGISTRY, USLake
from usequity.datasets.corporate_actions import alpaca, dividends_on, filing
from usequity.steps.actions import _days_traded

PAID = date(2018, 5, 16)
# LLL's holder before 2021 has no interval: only the later one, once KBSF, is known.
HISTORY = pl.DataFrame(
    {
        "symbol": ["KBSF", "LLL", "NLOK", "GEN"],
        "start_date": [None, date(2021, 10, 13), None, date(2022, 11, 8)],
        "end_date": [date(2021, 10, 12), None, date(2022, 11, 7), None],
        "security_id": ["S1", "S1", "S2", "S2"],
    }
)


def _events(*rows):
    return pl.DataFrame(
        rows,
        schema={"vendor_symbol": pl.String, "ex_date": pl.Date, "cash": pl.Float64},
        orient="row",
    )


def _bars(*symbols, day=PAID):
    def bars(asked):
        return pl.DataFrame(
            [(s, day) for s in symbols if s in asked],
            schema={"symbol": pl.String, "trade_date": pl.Date},
            orient="row",
        )

    return bars


class Alpaca:
    """Answers with *records* and counts what it was asked."""

    def __init__(self, *records, fails=False):
        self.records, self.fails, self.asked = records, fails, []

    def _each(self, requests, answer):
        return map(answer, requests)

    def walk(self, request, following):
        self.asked.append(request)
        if self.fails:
            raise FetchError(request, "down")
        rows = [{"symbol": s, "ex_date": d.isoformat(), "rate": c} for s, d, c in self.records]
        body = json.dumps({"corporate_actions": {"cash_dividends": rows}}).encode()
        assert following(request, body, []) is None
        return [(request, body)]


def _filed(events, bars, client=None, ask=True):
    client = client or Alpaca()
    out = dividends_on(client, HISTORY, events, bars, ask)
    return out.sort("vendor_symbol", "ex_date")["symbol"].to_list(), len(client.asked)


def test_a_rename_moves_a_dividend_when_the_filed_ticker_did_not_trade():
    assert _filed(_events(("GEN", PAID, 0.125)), _bars("NLOK")) == (["NLOK"], 0)


def test_a_former_holders_dividend_stays_when_only_its_ticker_traded():
    assert _filed(_events(("LLL", PAID, 0.8)), _bars("LLL")) == (["LLL"], 0)


def test_alpaca_settles_a_dividend_whose_two_tickers_traded():
    events = _events(("GEN", PAID, 0.125), ("LLL", PAID, 0.8))
    client = Alpaca(("NLOK", PAID, 0.125), ("LLL", PAID, 0.8))
    assert _filed(events, _bars("LLL", "KBSF", "GEN", "NLOK"), client) == (["NLOK", "LLL"], 1)
    (request,) = client.asked
    assert dict(request.params)["symbols"] == "GEN,KBSF,LLL,NLOK"


def test_an_unlisted_dividend_follows_its_pair_only_when_the_pair_agrees():
    other, third = date(2018, 5, 17), date(2018, 5, 18)
    events = _events(("GEN", PAID, 0.1), ("GEN", other, 0.2), ("GEN", third, 0.3))
    bars = _bars("GEN", "NLOK")
    one = Alpaca(("NLOK", PAID, 0.1))
    assert _filed(events, bars, one)[0] == ["NLOK"] * 3
    split = Alpaca(("NLOK", PAID, 0.1), ("GEN", other, 0.2))
    assert _filed(events, bars, split)[0] == ["NLOK", "GEN", "GEN"]


def test_a_dividend_nothing_settles_stays_as_filed():
    events, bars = _events(("GEN", PAID, 0.1)), _bars("GEN", "NLOK")
    assert _filed(events, bars, Alpaca())[0] == ["GEN"]
    another_amount = Alpaca(("NLOK", PAID, 0.4))
    assert _filed(events, bars, another_amount)[0] == ["GEN"]
    assert _filed(events, bars, ask=False) == (["GEN"], 0)


def test_a_dividend_alpaca_lists_under_both_tickers_is_kept_under_both():
    both = Alpaca(("GEN", PAID, 0.1), ("NLOK", PAID, 0.1))
    symbols, _ = _filed(_events(("GEN", PAID, 0.1)), _bars("GEN", "NLOK"), both)
    assert sorted(symbols) == ["GEN", "NLOK"]


def test_a_ticker_that_stopped_trading_or_starts_later_is_not_trading():
    events = _events(("GEN", PAID, 0.1))
    old = pl.concat([_bars("NLOK")(["NLOK"]), _bars("GEN", day=date(2018, 4, 1))(["GEN"])])
    late = pl.concat([_bars("NLOK")(["NLOK"]), _bars("GEN", day=date(2018, 5, 17))(["GEN"])])
    for bars in (old, late):
        assert _filed(events, lambda _symbols, bars=bars: bars) == (["NLOK"], 0)


def test_a_failed_witness_fails_the_refresh():
    events, bars = _events(("GEN", PAID, 0.1)), _bars("GEN", "NLOK")
    try:
        _filed(events, bars, Alpaca(fails=True))
    except FetchError:
        return
    raise AssertionError("a move Alpaca could not settle was stored")


def test_dividends_are_asked_in_batches_and_parsed():
    names = [f"S{n:03}" for n in range(alpaca.DIVIDEND_SYMBOLS + 1)]
    plan = alpaca.Dividends(names, PAID, PAID).plan(pl.DataFrame())
    assert [len(dict(r.params)["symbols"].split(",")) for r in plan] == [200, 1]
    assert all(isinstance(r, Request) for r in plan) and len({r.key for r in plan}) == 2
    assert alpaca.parse_dividends(b'{"corporate_actions": {}}').schema == filing.WITNESS


def test_a_frozen_bar_without_volume_is_not_trading(tmp_path):
    try:
        lake = USLake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))
    assert _days_traded(lake, ["A"]).is_empty()
    bar = {"trade_date": PAID, "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0}
    with lake.write("bars") as write:
        write.put(
            "daily_bars",
            pl.DataFrame([{**bar, "symbol": s, "volume": v} for s, v in (("A", 0), ("B", 5))]),
        )
        write.commit(message="bars")
    assert _days_traded(lake, ["A", "B"])["symbol"].to_list() == ["B"]
