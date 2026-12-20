"""First-fetch bars: Yahoo when there is no lake, raw prices restored across a split."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from usequity.ondemand import BarsUnavailable, bars, parse_chart

FIXTURE = Path(__file__).resolve().parents[1] / "plugins/yahoo/tests/fixtures/chart.json"


def test_parse_chart_restores_raw_prices_across_a_split():
    bars_frame, splits = parse_chart(FIXTURE.read_bytes(), "SPLT")
    assert splits and splits[0][1] == 2.0
    # Yahoo's chart prices are split-adjusted; the first two sessions undo the 2-for-1.
    assert bars_frame["close"].to_list()[:2] == [20.0, 21.0]
    assert bars_frame["close"].to_list()[-1] == 11.0
    assert bars_frame["origin"].unique().to_list() == ["live"]


def test_live_bars_fetch_and_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("USEQUITY_BARS_CACHE", str(tmp_path))
    body = FIXTURE.read_bytes()
    calls = {"n": 0}

    def fetch(symbol, start, end):
        calls["n"] += 1
        return body

    start = date(2026, 6, 1)
    end = date(2026, 6, 4)
    frame = bars("SPLT", start=start, end=end, lake=False, fetch=fetch)
    assert frame.height == 3
    assert calls["n"] == 1
    bars("SPLT", start=start, end=end, lake=False, fetch=fetch)
    assert calls["n"] == 1


def test_hfq_uses_the_split():
    body = FIXTURE.read_bytes()

    def fetch(symbol, start, end):
        return body

    frame = bars(
        "SPLT", start="2026-06-01", end="2026-06-04", adjust="hfq", lake=False, fetch=fetch
    )
    # First bar stays on its own scale; the post-split bar is doubled.
    assert frame["adj_close"].to_list()[0] == pytest.approx(frame["close"].to_list()[0])
    assert frame["adj_close"].to_list()[-1] == pytest.approx(frame["close"].to_list()[-1] * 2)


def test_too_many_symbols_are_refused():
    with pytest.raises(BarsUnavailable, match="at most"):
        bars([f"T{i}" for i in range(51)], lake=False)
