"""daily_bars: parsing, the cross-source flag, and an update against scripted sources."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from urllib.parse import parse_qs, urlparse

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError
from equitylake_core.lake import Lake
from equitylake_core.raw import RawArchive
from equitylake_core.source import Fetcher, Policy, Response

from usequity import REGISTRY
from usequity.datasets.daily_bars import DIVERGENCE
from usequity.sources import alpaca, massive
from usequity.symbols import plain
from usequity.update import update

FRIDAY, MONDAY = date(2026, 11, 13), date(2026, 11, 16)


def _bar(day, close, volume=100):
    return {
        "t": f"{day}T05:00:00Z",
        "o": 10.0,
        "h": 12.0,
        "l": 9.0,
        "c": close,
        "v": volume,
        "vw": 10.5,
        "n": 7,
    }


class Market:
    """Scripted Massive and Alpaca: what each says about each day."""

    def __init__(self):
        #: day -> {symbol: close} as Massive reports it; a missing day answers 403.
        self.grouped: dict[date, dict[str, float]] = {}
        #: day -> {symbol: close} as Alpaca reports it.
        self.bars: dict[date, dict[str, float]] = {}
        self.page_rows = 10000
        self.asked: list[tuple[str, dict]] = []

    def transport(self, url, headers, timeout):
        parts = urlparse(url)
        query = {name: values[0] for name, values in parse_qs(parts.query).items()}
        self.asked.append((parts.netloc, query))
        if parts.netloc == "api.massive.com":
            day = date.fromisoformat(parts.path.rsplit("/", 1)[1])
            if day not in self.grouped:
                return Response(403, b'{"status": "NOT_AUTHORIZED"}')
            results = [
                {"T": symbol, "o": 10.0, "h": 12.0, "l": 9.0, "c": close, "v": 99.5}
                for symbol, close in self.grouped[day].items()
            ]
            return Response(200, json.dumps({"results": results}).encode())
        day = date.fromisoformat(query["start"])
        wanted = sorted(set(query["symbols"].split(",")) & set(self.bars.get(day, {})))
        at = int(query.get("page_token", 0))
        page = wanted[at : at + self.page_rows]
        body = {
            "bars": {symbol: [_bar(day, self.bars[day][symbol])] for symbol in page},
            "next_page_token": str(at + self.page_rows)
            if at + self.page_rows < len(wanted)
            else None,
        }
        return Response(200, json.dumps(body).encode())

    def fetcher(self, root, *, with_massive=True):
        policies = {"alpaca": Policy("alpaca")}
        if with_massive:
            policies["massive"] = Policy("massive")
        return Fetcher(
            policies,
            archive=RawArchive(root / "raw"),
            transport=self.transport,
            sleep=lambda seconds: None,
        )


@pytest.fixture
def lake(tmp_path):
    try:
        return Lake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))


def test_only_symbols_every_source_spells_alike_are_plain():
    assert [
        plain(symbol) for symbol in ("AAPL", "BRK.B", "ABRpD", "AIIAr", "ABR.PRD", "A-B", "")
    ] == [
        True,
        True,
        False,
        False,
        False,
        False,
        False,
    ]


def test_bars_are_asked_for_under_the_ticker_of_the_day():
    requests = list(alpaca.bars_requests(["B", "A", "C", "A"], FRIDAY, FRIDAY, chunk=2))
    assert [request.key for request in requests] == [
        "bars/2026-11-13/2026-11-13/0",
        "bars/2026-11-13/2026-11-13/1",
    ]
    first = dict(requests[0].params)
    assert first["symbols"] == "A,B" and dict(requests[1].params)["symbols"] == "C"
    assert (first["asof"], first["adjustment"], first["feed"]) == ("-", "raw", "sip")


def test_a_page_of_bars_is_one_row_per_symbol_per_session():
    body = json.dumps({"bars": {"A": [_bar("2026-11-12", 11.0), _bar("2026-11-13", 11.5, 2.5)]}})
    frame = alpaca.parse_bars(body.encode())
    assert frame.schema == pl.Schema(alpaca.BARS_SCHEMA)
    assert frame.select("date", "symbol", "close", "volume", "trades").rows() == [
        (date(2026, 11, 12), "A", 11.0, 100.0, 7),
        (date(2026, 11, 13), "A", 11.5, 2.5, 7),
    ]
    assert alpaca.parse_bars(b'{"bars": {}, "next_page_token": null}').is_empty()
    assert massive.parse_grouped(b'{"resultsCount": 0}').is_empty()


def test_an_update_stores_each_finished_session_and_flags_a_disagreement(lake):
    market = Market()
    market.grouped[FRIDAY] = {"AAA": 11.0, "BBB": 11.0, "CCCpA": 11.0, "NEW": 11.0}
    market.bars[FRIDAY] = {"AAA": 11.0, "BBB": 11.25, "CCCpA": 11.0}
    market.page_rows = 1
    # Saturday: Friday's session is finished, and it is the only one in the window.
    report = update(
        lake,
        now=datetime(2026, 11, 14, 12, 0, tzinfo=UTC),
        since=FRIDAY,
        identity=False,
        fetcher=market.fetcher(lake.root),
    )
    assert report.missing == [] and report.notes == []
    assert report.requests == {"massive": 1, "alpaca": 2}
    asked = [query for host, query in market.asked if host == "data.alpaca.markets"]
    # The preferred share is not asked for; the symbol without a bar is simply absent.
    assert asked[0]["symbols"] == "AAA,BBB,NEW"
    stored = lake.load("daily_bars")
    assert stored.select("date", "symbol", "close", "source", "flags").rows() == [
        (FRIDAY, "AAA", 11.0, "alpaca", []),
        (FRIDAY, "BBB", 11.25, "alpaca", [DIVERGENCE]),
    ]
    assert [commit.partitions.get("daily_bars") for commit in report.commits] == [
        None,
        ("2026-11",),
    ]
    # Both sources' answers are kept as they arrived.
    archive = RawArchive(lake.root / "raw")
    assert [entry["key"] for entry in archive.entries("massive")] == ["grouped/2026-11-13"]
    assert [entry["key"] for entry in archive.entries("alpaca")] == [
        "bars/2026-11-13/2026-11-13/0",
        "bars/2026-11-13/2026-11-13/0#2",
    ]
    replayed = alpaca.parse_bars(archive.latest("alpaca", "bars/2026-11-13/2026-11-13/0"))
    assert replayed["symbol"].to_list() == ["AAA"]


def test_a_stored_session_is_not_asked_for_again_and_an_open_one_not_yet(lake):
    market = Market()
    market.grouped[FRIDAY] = market.bars[FRIDAY] = {"AAA": 11.0}
    fetcher = market.fetcher(lake.root)
    update(
        lake,
        now=datetime(2026, 11, 14, 12, 0, tzinfo=UTC),
        since=FRIDAY,
        identity=False,
        fetcher=fetcher,
    )
    # Monday 20:00 UTC: the session closes at 21:00.
    during = update(
        lake,
        now=datetime(2026, 11, 16, 20, 0, tzinfo=UTC),
        since=FRIDAY,
        identity=False,
        fetcher=fetcher,
    )
    assert during.commits == [] and during.missing == []
    assert fetcher.requests == {"massive": 1, "alpaca": 1}


def test_without_the_second_source_the_last_sessions_symbols_are_asked_for(lake):
    market = Market()
    market.grouped[FRIDAY] = market.bars[FRIDAY] = {"AAA": 11.0, "BBB": 11.0}
    market.bars[MONDAY] = {"AAA": 12.0, "BBB": 12.0, "NEW": 12.0}
    fetcher = market.fetcher(lake.root)
    update(
        lake,
        now=datetime(2026, 11, 14, 12, 0, tzinfo=UTC),
        since=FRIDAY,
        identity=False,
        fetcher=fetcher,
    )
    report = update(
        lake,
        now=datetime(2026, 11, 17, 12, 0, tzinfo=UTC),
        since=FRIDAY,
        identity=False,
        fetcher=fetcher,
    )
    assert report.missing == []
    assert any("no second source for 2026-11-16" in note for note in report.notes)
    assert any(
        "asked for the 2 symbols of the last stored session" in note for note in report.notes
    )
    monday = lake.load("daily_bars", start=MONDAY)
    assert monday.select("symbol", "flags").rows() == [("AAA", []), ("BBB", [])]


def test_a_session_no_source_serves_stays_missing(lake):
    market = Market()
    report = update(
        lake,
        now=datetime(2026, 11, 14, 12, 0, tzinfo=UTC),
        since=FRIDAY,
        identity=False,
        fetcher=market.fetcher(lake.root, with_massive=False),
    )
    assert report.missing == [FRIDAY]
    assert report.notes == ["2026-11-13: no symbols to ask for"]
    assert lake.load("daily_bars").is_empty()
