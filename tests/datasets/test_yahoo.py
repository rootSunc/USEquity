"""Yahoo: raw prices restored from adjusted ones, a watchlist kept current, and no mixing of sources."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError
from equitylake_core.source import Fetcher, Policy, Response

from usequity import REGISTRY, USLake
from usequity.market import ROLES
from usequity.roles import resolve
from usequity.sources import yahoo
from usequity.update import replace_sources, update


def _stamp(day: date) -> int:
    # 09:30 New York, as Yahoo stamps a daily bar.
    return int(datetime(day.year, day.month, day.day, 14, 30, tzinfo=UTC).timestamp())


def chart(rows, splits=(), dividends=()):
    """A chart answer: *rows* are (day, raw close); prices are adjusted as Yahoo does."""

    def factor(on):
        value = 1.0
        for when, numerator, denominator in splits:
            if when > on:
                value *= numerator / denominator
        return value

    closes = [close / factor(day) for day, close in rows]
    return json.dumps(
        {
            "chart": {
                "result": [
                    {
                        "meta": {"gmtoffset": -18000},
                        "timestamp": [_stamp(day) for day, _ in rows],
                        "events": {
                            "splits": {
                                str(_stamp(w)): {
                                    "date": _stamp(w),
                                    "numerator": n,
                                    "denominator": d,
                                }
                                for w, n, d in splits
                            },
                            "dividends": {
                                str(_stamp(w)): {"date": _stamp(w), "amount": cash / factor(w)}
                                for w, cash in dividends
                            },
                        },
                        "indicators": {
                            "quote": [
                                {
                                    "open": closes,
                                    "high": closes,
                                    "low": closes,
                                    "close": closes,
                                    "volume": [1000 * factor(day) for day, _ in rows],
                                }
                            ]
                        },
                    }
                ]
            }
        }
    ).encode()


D1, D2, D3, D4 = date(2026, 6, 1), date(2026, 6, 2), date(2026, 6, 3), date(2026, 6, 4)


def test_split_adjusted_prices_and_dividends_are_restored():
    body = chart(
        [(D1, 400.0), (D2, 404.0), (D3, 101.0)], splits=[(D3, 4, 1)], dividends=[(D2, 0.96)]
    )
    bars, actions = yahoo.parse_chart(body, "BRK.B")
    assert bars.select("date", "close", "volume").rows() == [
        (D1, 400.0, 1000.0),
        (D2, 404.0, 1000.0),
        (D3, 101.0, 1000.0),
    ]
    assert bars["flags"].to_list() == [[], [], []]
    split = actions.filter(pl.col("action") == "split").row(0, named=True)
    assert (split["split_from"], split["split_to"], split["kind"]) == (1.0, 4.0, "split")
    assert actions.filter(pl.col("action") == "dividend")["cash"].to_list() == [0.96]


def test_rows_before_a_recent_odd_ratio_event_are_flagged():
    long_ago = [(D1 - timedelta(days=200), 50.0), (D1 - timedelta(days=199), 40.0)]
    recent = [(D1, 40.0), (D4, 37.0)]
    body = chart(
        long_ago + recent,
        splits=[(D1 - timedelta(days=199), 1250, 1000), (D4, 1081, 1000)],
    )
    bars, actions = yahoo.parse_chart(body, "GE")
    assert bars["close"].to_list() == [50.0, 40.0, 40.0, 37.0]
    assert bars["flags"].to_list() == [[yahoo.GUESSED]] * 3 + [[]]
    assert set(actions["kind"]) == {"odd_ratio"}


class Chart:
    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def transport(self, url, headers, timeout):
        path = urlparse(url)
        symbol = path.path.rsplit("/", 1)[-1]
        self.asked.append((symbol, parse_qs(path.query)["period1"][0]))
        if symbol not in self.answers:
            return Response(404, b"{}")
        return Response(200, self.answers[symbol])

    def fetcher(self):
        return Fetcher({"yahoo": Policy("yahoo")}, transport=self.transport, sleep=lambda s: None)


@pytest.fixture
def lake(tmp_path):
    try:
        made = USLake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))
    (made.root / "lake.toml").write_text(
        '[sources.yahoo]\nenabled = true\n\n[watchlist]\nsymbols = ["BRK.B", "GONE"]\n'
    )
    return made


YAHOO = resolve(ROLES, {"alpaca": "no key", "massive": "no key", "sec": "no", "yahoo": ""}, {})
NOW = datetime(2026, 6, 5, 12, tzinfo=UTC)


def test_a_watchlist_lake_keeps_bars_and_actions_from_yahoo(lake):
    market = Chart({"BRK-B": chart([(D1, 400.0), (D2, 404.0), (D3, 101.0)], splits=[(D3, 4, 1)])})
    report = update(lake, now=NOW, fetcher=market.fetcher(), roles=YAHOO, identity=False)
    bars = lake.load("daily_bars")
    assert bars.select("symbol", "close", "source").rows() == [
        ("BRK.B", 400.0, "yahoo"),
        ("BRK.B", 404.0, "yahoo"),
        ("BRK.B", 101.0, "yahoo"),
    ]
    assert "GONE: not on Yahoo (delisted, or not its ticker)" in report.notes
    assert lake.load("corporate_actions")["source"].to_list() == ["yahoo"]
    assert lake.load("daily_bars", adjust="split")["close"].to_list() == [100.0, 101.0, 101.0]
    # The next run asks only for the last days.
    update(lake, now=NOW, fetcher=market.fetcher(), roles=YAHOO, identity=False)
    # Ten days before the last stored session, not 2016 again.
    first = market.asked[-2][1]
    assert int(first) == int(datetime(2026, 5, 24, tzinfo=UTC).timestamp())


def test_sources_are_not_mixed_until_replaced(lake):
    market = Chart({"BRK-B": chart([(D1, 400.0), (D2, 404.0)])})
    update(lake, now=NOW, fetcher=market.fetcher(), roles=YAHOO, identity=False)
    alpaca = resolve(ROLES, {"alpaca": "", "massive": "no", "sec": "no", "yahoo": ""}, {})
    report = update(
        lake, now=NOW, fetcher=market.fetcher(), roles=alpaca, identity=False, actions=False
    )
    assert any("not mixed" in note and "daily_bars" in note for note in report.notes)
    assert set(lake.load("daily_bars")["source"]) == {"yahoo"}
    # Replacing empties the table first; Alpaca then fills it by month (not served here).
    replaced = replace_sources(
        lake, market.fetcher(), alpaca, date(2026, 6, 1), now=NOW, progress=lambda line: None
    )
    assert lake.load("daily_bars").is_empty()
    assert replaced.commits
