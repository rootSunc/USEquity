"""Replay a chart answer from a shape-faithful fixture, not from archived Yahoo bytes.

Yahoo is not redistributable: ``fixtures/chart.json`` has the chart endpoint's
field shape with invented numbers. It is the saved body ``parse_chart`` reads.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import polars as pl
from equitylake_core.source import ReplayFetcher, gather
from usequity_yahoo.chart import YahooChart, parse_chart

from usequity.plugins import split_answer

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _body(vendor: str, name: str) -> bytes:
    assert vendor == "yahoo"
    return (FIXTURES / name).read_bytes()


def test_a_saved_chart_replays_bars_and_actions_from_one_request():
    start, end = date(2026, 6, 1), date(2026, 6, 3)
    body = _body("yahoo", "chart.json")
    bars, actions = parse_chart(body, "BRK.B")
    assert bars.select("trade_date", "close", "volume").rows() == [
        (start, 20.0, 1000.0),
        (date(2026, 6, 2), 21.0, 1000.0),
        (end, 11.0, 1000.0),
    ]
    assert actions.filter(pl.col("action_type") == "split").select(
        "split_from", "split_to"
    ).rows() == [(1.0, 2.0)]
    assert actions.filter(pl.col("action_type") == "cash_dividend")["cash"].to_list() == [0.5]

    gaps = pl.DataFrame({"period": [end.isoformat()], "entity": ["BRK.B"]})
    source = YahooChart({"BRK.B": start}, end, actions=True)
    planned = source.plan(gaps)
    assert [request.key for request in planned] == [f"chart/BRK.B/{start}/{end}"]
    gathered = gather(ReplayFetcher({planned[0].key: [body]}), source, gaps)
    assert gathered.failed == []
    replayed, events = split_answer(gathered.rows)
    assert (
        replayed.select("trade_date", "symbol", "close").rows()
        == bars.select("trade_date", "symbol", "close").rows()
    )
    assert (
        events.select("ex_date", "action_type", "cash").rows()
        == actions.select("ex_date", "action_type", "cash").rows()
    )
