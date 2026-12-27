"""First-fetch bars: Yahoo when there is no lake, raw prices restored across a split."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from usequity.query.ondemand import BarsUnavailable, bars, parse_chart

FIXTURE = Path(__file__).resolve().parents[2] / "plugins/yahoo/tests/fixtures/chart.json"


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

    # English aliases match the canonical split adjustments without a lake.
    backward = bars(
        "SPLT", start="2026-06-01", end="2026-06-04", adjust="backward", lake=False, fetch=fetch
    )
    assert backward.equals(frame)
    split = bars(
        "SPLT", start="2026-06-01", end="2026-06-04", adjust="split", lake=False, fetch=fetch
    )
    qfq = bars("SPLT", start="2026-06-01", end="2026-06-04", adjust="qfq", lake=False, fetch=fetch)
    assert split.equals(qfq)


def test_too_many_symbols_are_refused():
    with pytest.raises(BarsUnavailable, match="at most"):
        bars([f"T{i}" for i in range(51)], lake=False)


def _stamp(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, 14, 30, tzinfo=UTC).timestamp())


def _chart(days: list[date], closes: list[float], volumes: list[float | None], splits):
    events = {
        "splits": {
            str(i): {"date": _stamp(when), "numerator": numerator, "denominator": denominator}
            for i, (when, numerator, denominator) in enumerate(splits)
        }
    }
    return json.dumps(
        {
            "chart": {
                "result": [
                    {
                        "meta": {"gmtoffset": 0},
                        "timestamp": [_stamp(day) for day in days],
                        "events": events,
                        "indicators": {
                            "quote": [
                                {
                                    "open": closes,
                                    "high": closes,
                                    "low": closes,
                                    "close": closes,
                                    "volume": volumes,
                                }
                            ]
                        },
                    }
                ]
            }
        }
    ).encode()


def test_a_split_after_the_window_still_restores_the_raw_price(tmp_path, monkeypatch):
    monkeypatch.setenv("USEQUITY_BARS_CACHE", str(tmp_path))
    before = [date(2026, 6, 1), date(2026, 6, 2)]
    split_day = date(2026, 6, 3)
    asked = {}

    def fetch(symbol, start, end):
        asked["end"] = end
        days = before + [split_day] if end >= split_day else before
        closes = [10.0, 10.0] + ([20.0] if end >= split_day else [])
        splits = [(split_day, 2, 1)] if end >= split_day else []
        return _chart(days, closes, [100.0] * len(days), splits)

    frame = bars("SPLT", start="2026-06-01", end="2026-06-02", lake=False, fetch=fetch)
    assert asked["end"] >= date.today()
    assert frame["close"].to_list() == [20.0, 20.0]


def test_a_missing_volume_stays_missing_and_a_missing_symbol_is_reported(tmp_path, monkeypatch):
    monkeypatch.setenv("USEQUITY_BARS_CACHE", str(tmp_path))
    day = date(2026, 6, 1)

    def fetch(symbol, start, end):
        if symbol == "EMPTY":
            return b'{"chart": {"result": []}}'
        return _chart([day], [10.0], [None], [])

    one = bars("QUIET", start=day, end=day, lake=False, fetch=fetch)
    assert one["volume"].to_list() == [None]
    with pytest.raises(BarsUnavailable, match="EMPTY"):
        bars(["QUIET", "EMPTY"], start=day, end=day, lake=False, fetch=fetch)


def test_stored_bars_do_not_need_alpaca(tmp_path, monkeypatch):
    monkeypatch.delenv("APCA_API_KEY_ID", raising=False)
    monkeypatch.delenv("APCA_API_SECRET_KEY", raising=False)
    from usequity import bars as read_bars
    from usequity import sample

    sample.build(tmp_path / "lake")
    frame = read_bars("WIN", start="2024-01-02", end="2024-01-03", root=tmp_path / "lake")
    assert frame.height == 2
    assert set(frame["origin"]) == {"lake"}
