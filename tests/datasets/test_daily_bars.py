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
from usequity.datasets.daily_bars.alpaca import BARS_SCHEMA, bars_requests, parse_bars
from usequity.datasets.daily_bars.massive import grouped_request, parse_grouped
from usequity.market import BUILT_IN_ROLES
from usequity.roles import resolve
from usequity.steps.run import backfill, replace_sources, roles_for, update
from usequity.symbols import plain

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


def _last_day(end: str) -> date:
    """The New York day a request's ``end`` falls on."""
    from zoneinfo import ZoneInfo

    if "T" not in end:
        return date.fromisoformat(end)
    moment = datetime.fromisoformat(end.replace("Z", "+00:00"))
    return moment.astimezone(ZoneInfo("America/New_York")).date()


class Market:
    """Scripted Massive and Alpaca: what each says about each day."""

    def __init__(self):
        #: day -> {symbol: close} as Massive reports it; a missing day answers 403.
        self.grouped: dict[date, dict[str, float]] = {}
        #: day -> {symbol: close} as Alpaca reports it.
        self.bars: dict[date, dict[str, float]] = {}
        self.page_rows = 10000
        self.asked: list[tuple[str, dict]] = []
        #: symbol -> the trades Alpaca reports in any closing window.
        self.trades: dict[str, list[dict]] = {}

    def transport(self, url, headers, timeout):
        parts = urlparse(url)
        query = {name: values[0] for name, values in parse_qs(parts.query).items()}
        self.asked.append((parts.netloc, query))
        if parts.path.endswith("/trades"):
            return Response(200, json.dumps({"trades": self.trades}).encode())
        if parts.netloc == "api.massive.com":
            day = date.fromisoformat(parts.path.rsplit("/", 1)[1])
            if day not in self.grouped:
                return Response(403, b'{"status": "NOT_AUTHORIZED"}')
            # A close of None is a row without trades: one price, no volume, no count.
            results = [
                {"T": symbol, "o": 10.0, "h": 12.0, "l": 9.0, "c": close, "v": 99.5}
                if close is not None
                else {"T": symbol, "o": 24.6, "h": 24.6, "l": 24.6, "c": 24.6, "v": 0}
                for symbol, close in self.grouped[day].items()
            ]
            return Response(200, json.dumps({"results": results}).encode())
        first, last = date.fromisoformat(query["start"][:10]), _last_day(query["end"])
        asked = set(query["symbols"].split(","))
        wanted = sorted(
            (symbol, day)
            for day, closes in self.bars.items()
            if first <= day <= last
            for symbol in closes
            if symbol in asked
        )
        at = int(query.get("page_token", 0))
        bars: dict[str, list] = {}
        for symbol, day in wanted[at : at + self.page_rows]:
            bars.setdefault(symbol, []).append(_bar(day, self.bars[day][symbol]))
        body = {
            "bars": bars,
            "next_page_token": str(at + self.page_rows)
            if at + self.page_rows < len(wanted)
            else None,
        }
        return Response(200, json.dumps(body).encode())

    def fetcher(self, root, *, with_massive=True):
        # OpenFIGI needs no key, so a real lake always has it.
        policies = {"alpaca": Policy("alpaca"), "openfigi": Policy("openfigi")}
        if with_massive:
            policies["massive"] = Policy("massive")
        return Fetcher(
            policies,
            archive=RawArchive(root),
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


def test_structural_errors_are_rejected_but_price_warnings_are_kept(lake):
    bars = pl.DataFrame(
        {
            "trade_date": [FRIDAY, FRIDAY],
            "symbol": ["FLAGGED", "BROKEN"],
            "open": [10.0, 10.0],
            "high": [12.0, 9.0],
            "low": [9.0, 11.0],
            "close": [10.0, 10.0],
            "source": ["alpaca", "alpaca"],
            "flags": [[DIVERGENCE], []],
        }
    )
    with lake.write("bar-quality") as write:
        assert write.put("daily_bars", bars) == 1
        commit = write.commit()

    assert commit.rejected["daily_bars"]
    stored = lake.load("daily_bars", columns=["symbol", "source", "flags"])
    assert stored.rows() == [("FLAGGED", "alpaca", [DIVERGENCE])]


def test_alpaca_bars_plan_the_window_and_name_each_symbol():
    from usequity.datasets.daily_bars.alpaca import AlpacaBars

    gaps = pl.DataFrame({"period": ["2026-11-13"] * 3, "entity": ["B", "A", "C"]})
    planned = AlpacaBars(FRIDAY, FRIDAY, chunk=2).plan(gaps)
    assert [request.key for request in planned] == [
        "bars/2026-11-13/2026-11-13/0",
        "bars/2026-11-13/2026-11-13/1",
    ]
    assert planned[0].cells == (("2026-11-13", "A"), ("2026-11-13", "B"))
    assert planned[1].cells == (("2026-11-13", "C"),)
    assert dict(planned[0].params)["symbols"] == "A,B"


def test_grouped_daily_plans_one_request_per_session():
    from usequity.datasets.daily_bars.massive import GroupedDaily

    gaps = pl.DataFrame({"period": ["2026-11-16", "2026-11-13"], "entity": ["", ""]})
    planned = GroupedDaily().plan(gaps)
    assert [request.key for request in planned] == [
        "grouped/2026-11-13",
        "grouped/2026-11-16",
    ]
    assert planned[0].cells == (("2026-11-13", ""),)


def test_bars_are_asked_for_under_the_ticker_of_the_day():
    requests = list(bars_requests(["B", "A", "C", "A"], FRIDAY, FRIDAY, chunk=2))
    assert [request.key for request in requests] == [
        "bars/2026-11-13/2026-11-13/0",
        "bars/2026-11-13/2026-11-13/1",
    ]
    first = dict(requests[0].params)
    assert first["symbols"] == "A,B" and dict(requests[1].params)["symbols"] == "C"
    assert (first["asof"], first["adjustment"], first["feed"]) == ("-", "raw", "sip")


def test_a_page_of_bars_is_one_row_per_symbol_per_session():
    body = json.dumps({"bars": {"A": [_bar("2026-11-12", 11.0), _bar("2026-11-13", 11.5, 2.5)]}})
    frame = parse_bars(body.encode())
    assert frame.schema == pl.Schema(BARS_SCHEMA)
    assert frame.select("trade_date", "symbol", "close", "volume", "trades").rows() == [
        (date(2026, 11, 12), "A", 11.0, 100.0, 7),
        (date(2026, 11, 13), "A", 11.5, 2.5, 7),
    ]
    assert parse_bars(b'{"bars": {}, "next_page_token": null}').is_empty()
    assert parse_grouped(b'{"resultsCount": 0}').is_empty()


def test_an_update_stores_each_finished_session_and_flags_a_disagreement(lake):
    from usequity.datasets.daily_bars.coverage import pending
    from usequity.health import coverage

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
        actions=False,
        fetcher=market.fetcher(lake.root),
    )
    assert report.missing == [FRIDAY]
    assert pending(lake) == {FRIDAY: {"NEW"}}
    plan = coverage(lake, now=datetime(2026, 11, 14, 12, tzinfo=UTC))
    assert FRIDAY.isoformat() in {cell.period for cell in plan.datasets["daily_bars"].gaps()}
    # Two pages of bars, then the session's closing prints for its official closes.
    assert report.requests == {"massive": 1, "alpaca": 3}
    asked = [query for host, query in market.asked if host == "data.alpaca.markets"]
    # The preferred share is not asked for; the symbol without a bar is simply absent.
    assert asked[0]["symbols"] == "AAA,BBB,NEW"
    stored = lake.load("daily_bars")
    assert stored.select("trade_date", "symbol", "close", "source", "flags").rows() == [
        (FRIDAY, "AAA", 11.0, "alpaca", []),
        (FRIDAY, "BBB", 11.25, "alpaca", [DIVERGENCE]),
    ]
    # The calendar, the session's bars, then its (empty) official closes.
    assert [commit.partitions.get("daily_bars") for commit in report.commits] == [
        None,
        ("2026-11",),
        None,
    ]
    # Both sources' answers are kept as they arrived, the closing trades too.
    archive = RawArchive(lake.root)
    assert [entry["key"] for entry in archive.entries("massive")] == ["grouped/2026-11-13"]
    assert [entry["key"] for entry in archive.entries("alpaca")] == [
        "bars/2026-11-13/2026-11-13/0",
        "bars/2026-11-13/2026-11-13/0#2",
        "trades/2026-11-13T21:00:00Z/2026-11-13T21:05:00Z/0",
    ]
    replayed = parse_bars(archive.latest("alpaca", "bars/2026-11-13/2026-11-13/0"))
    assert replayed["symbol"].to_list() == ["AAA"]

    # The primary still has no bar. Backfill keeps the gap, even without the
    # reference source configured or a security identity table.
    market.asked.clear()
    incomplete = backfill(
        lake,
        market.fetcher(lake.root, with_massive=False),
        FRIDAY,
        now=datetime(2026, 11, 14, 12, tzinfo=UTC),
    )
    assert incomplete.missing == [FRIDAY] and not incomplete.commits
    assert [query["symbols"] for _, query in market.asked] == ["NEW"]

    # Once the missing bar arrives, an earlier empty answer for the official
    # closes no longer suppresses a closing-print request.
    market.asked.clear()
    market.bars[FRIDAY]["NEW"] = 11.0
    recovered = update(
        lake,
        now=datetime(2026, 11, 14, 12, tzinfo=UTC),
        since=FRIDAY,
        identity=False,
        actions=False,
        fetcher=market.fetcher(lake.root),
    )
    assert recovered.missing == [] and pending(lake) == {}
    assert [query["symbols"] for _, query in market.asked] == ["NEW", "AAA,BBB,NEW"]
    assert lake.load("daily_bars")["symbol"].to_list() == ["AAA", "BBB", "NEW"]


def test_a_row_without_trades_is_no_evidence_that_a_symbol_traded(lake):
    from usequity.datasets.daily_bars import coverage as bar_coverage

    market = Market()
    # IVEA had a placeholder price the day before its first trade (2026-11-24).
    market.grouped[FRIDAY] = {"AAA": 11.0, "IVEA": None}
    market.bars[FRIDAY] = {"AAA": 11.0}
    run = dict(identity=False, actions=False, since=FRIDAY)
    now = datetime(2026, 11, 14, 12, tzinfo=UTC)
    first = update(lake, now=now, fetcher=market.fetcher(lake.root), **run)
    assert first.missing == [] and bar_coverage.pending(lake) == {}

    # A gap recorded before rows without trades were left out heals on the
    # next run: the archived answer no longer counts the symbol as traded.
    with lake.write("stale-gap") as write:
        bar_coverage.record(write, FRIDAY, None, {"IVEA"})
        write.commit()
    assert bar_coverage.pending(lake) == {FRIDAY: {"IVEA"}}
    market.asked.clear()
    second = update(lake, now=now, fetcher=market.fetcher(lake.root), **run)
    assert second.missing == [] and bar_coverage.pending(lake) == {}
    assert not [query for host, query in market.asked if "IVEA" in query.get("symbols", "")]


def test_a_stored_session_is_not_asked_for_again_and_an_open_one_not_yet(lake):
    market = Market()
    market.grouped[FRIDAY] = market.bars[FRIDAY] = {"AAA": 11.0}
    fetcher = market.fetcher(lake.root)
    update(
        lake,
        now=datetime(2026, 11, 14, 12, 0, tzinfo=UTC),
        since=FRIDAY,
        identity=False,
        actions=False,
        fetcher=fetcher,
    )
    # Monday 20:00 UTC: the session closes at 21:00.
    during = update(
        lake,
        now=datetime(2026, 11, 16, 20, 0, tzinfo=UTC),
        since=FRIDAY,
        identity=False,
        actions=False,
        fetcher=fetcher,
    )
    assert during.commits == [] and during.missing == []
    # Friday's bars and closing prints, once: an open session is asked for neither.
    assert fetcher.requests == {"massive": 1, "alpaca": 2}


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
        actions=False,
        fetcher=fetcher,
    )
    report = update(
        lake,
        now=datetime(2026, 11, 17, 12, 0, tzinfo=UTC),
        since=FRIDAY,
        identity=False,
        actions=False,
        fetcher=fetcher,
    )
    assert report.missing == [MONDAY]
    assert any("no second source for 2026-11-16" in note for note in report.notes)
    assert any(
        "asked for the 2 symbols of the last stored session" in note for note in report.notes
    )
    monday = lake.load("daily_bars", start=MONDAY)
    assert monday.select("symbol", "flags").rows() == [("AAA", []), ("BBB", [])]
    market.grouped[MONDAY] = market.bars[MONDAY]
    market.asked.clear()
    recovered = update(
        lake,
        now=datetime(2026, 11, 17, 12, tzinfo=UTC),
        since=FRIDAY,
        identity=False,
        actions=False,
        fetcher=fetcher,
    )
    assert recovered.missing == []
    assert [query["symbols"] for _, query in market.asked if "timeframe" in query] == ["NEW"]


def test_a_session_no_source_serves_stays_missing(lake):
    market = Market()
    report = update(
        lake,
        now=datetime(2026, 11, 14, 12, 0, tzinfo=UTC),
        since=FRIDAY,
        identity=False,
        actions=False,
        fetcher=market.fetcher(lake.root, with_massive=False),
    )
    assert report.missing == [FRIDAY]
    assert "2026-11-13: no symbols to ask for" in report.notes
    assert lake.load("daily_bars").is_empty()


def test_an_empty_role_is_said_once_with_what_it_costs(lake):
    market = Market()
    market.bars[FRIDAY] = {"AAA": 11.0}
    report = update(
        lake,
        now=datetime(2026, 11, 14, 12, 0, tzinfo=UTC),
        since=FRIDAY,
        identity=False,
        actions=False,
        fetcher=market.fetcher(lake.root, with_massive=False),
    )
    said = [note for note in report.notes if "no verify source" in note]
    assert len(said) == 1 and said[0].startswith("daily_bars: no verify source, so each day asks")
    assert any(note.startswith("securities: no primary source") for note in report.notes)
    assert any(note.startswith("corporate_actions: no primary source") for note in report.notes)


def test_a_lake_can_leave_verification_out_though_it_could_verify(lake):
    market = Market()
    market.grouped[FRIDAY] = market.bars[FRIDAY] = {"AAA": 11.0}
    fetcher = market.fetcher(lake.root)
    roles = resolve(
        BUILT_IN_ROLES,
        {"alpaca": "", "massive": ""},
        {"datasets": {"daily_bars": {"verify": False}}},
    )
    report = update(
        lake,
        now=datetime(2026, 11, 14, 12, 0, tzinfo=UTC),
        since=FRIDAY,
        identity=False,
        actions=False,
        fetcher=fetcher,
        roles=roles,
    )
    assert fetcher.requests.get("massive", 0) == 0
    assert report.missing == [FRIDAY]  # nothing stored yet, so no tickers to ask for
    assert any(note.startswith("daily_bars: no verify source") for note in report.notes)


def test_without_a_primary_source_no_bars_are_asked_for(lake):
    market = Market()
    market.grouped[FRIDAY] = market.bars[FRIDAY] = {"AAA": 11.0}
    fetcher = market.fetcher(lake.root)
    roles = resolve(BUILT_IN_ROLES, {"alpaca": "no credentials", "massive": ""}, {})
    report = update(
        lake,
        now=datetime(2026, 11, 14, 12, 0, tzinfo=UTC),
        since=FRIDAY,
        identity=False,
        actions=False,
        fetcher=fetcher,
        roles=roles,
    )
    assert fetcher.requests == {} and report.missing == []
    assert any(note.startswith("daily_bars: no primary source") for note in report.notes)


def test_a_backfill_fetches_the_sessions_without_bars_a_month_at_a_time(lake):
    market = Market()
    october, november = date(2026, 10, 30), date(2026, 11, 2)
    market.grouped[FRIDAY] = market.bars[FRIDAY] = {"AAA": 11.0}
    market.bars[october] = {"AAA": 9.0, "GONE": 9.5, "LATER": 10.5}
    market.bars[november] = {"AAA": 10.0, "LATER": 11.5}
    fetcher = market.fetcher(lake.root)
    now = datetime(2026, 11, 14, 12, 0, tzinfo=UTC)
    assert backfill(lake, fetcher, october, now=now).notes == [
        "security identity is empty: run `useq sync --identity` first"
    ]
    update(lake, now=now, since=FRIDAY, identity=False, actions=False, fetcher=fetcher)
    history = pl.DataFrame(
        {
            "symbol": ["AAA", "GONE", "LATER", "LATER"],
            "start_date": [date(1970, 1, 1), date(1970, 1, 1), date(1970, 1, 1), date(2026, 11, 1)],
            "end_date": [None, date(2026, 10, 30), date(2026, 9, 30), None],
            "security_id": ["US0000001", "US0000002", "US0000003", "US0000004"],
            "basis": ["directory"] * 4,
        }
    )
    with lake.write("identity") as write:
        write.replace("security_attributes", history)
        write.commit()
    market.asked.clear()
    lines: list[str] = []
    report = backfill(lake, fetcher, date(2026, 10, 29), now=now, progress=lines.append)
    asked = [
        (query["start"], _last_day(query["end"]).isoformat(), query["symbols"])
        for _, query in market.asked
        if "timeframe" in query
    ]
    # November first. Every known ticker is asked, so a reused ticker's earlier
    # holder (LATER in October) comes back with the month.
    assert asked == [
        ("2026-11-02", "2026-11-12", "AAA,GONE,LATER"),
        ("2026-10-29", "2026-10-30", "AAA,GONE,LATER"),
    ]
    assert [line.split(":")[0] for line in lines] == ["2026-11", "2026-10"]
    stored = lake.load("daily_bars").select("trade_date", "symbol", "close").rows()
    assert stored == [
        (october, "AAA", 9.0),
        (october, "GONE", 9.5),
        (october, "LATER", 10.5),
        (november, "AAA", 10.0),
        (november, "LATER", 11.5),
        (FRIDAY, "AAA", 11.0),
    ]
    # Sessions the source had nothing for are reported, and asked for again next time.
    assert october not in report.missing and date(2026, 10, 29) in report.missing
    assert sum("daily_bars" in commit.rows for commit in report.commits) == 2
    assert lake.load("returns").height == lake.load("daily_bars").height
    from usequity.steps import derivations

    assert not derivations.due(lake, "returns")


def test_alpaca_switch_waits_for_official_closes_before_publishing(lake):
    now = datetime(2026, 11, 14, 12, tzinfo=UTC)
    update(lake, now=now)
    with lake.write("yahoo") as write:
        write.put(
            "security_attributes",
            pl.DataFrame(
                {"symbol": ["AAA"], "start_date": [date(1970, 1, 1)], "security_id": ["US1"]}
            ),
        )
        write.put(
            "daily_bars",
            pl.DataFrame(
                {"trade_date": [FRIDAY], "symbol": ["AAA"], "close": [9.0], "source": ["yahoo"]}
            ),
        )
        before = write.commit().snapshot

    market = Market()
    market.bars[FRIDAY] = {"AAA": 11.0}
    result = Response(503, b"{}")

    def transport(url, headers, timeout):
        if urlparse(url).path.endswith("/trades"):
            return result
        return market.transport(url, headers, timeout)

    fetcher = Fetcher({"alpaca": Policy("alpaca")}, transport=transport, sleep=lambda _: None)
    roles = roles_for(fetcher)
    failed = replace_sources(lake, fetcher, roles, FRIDAY, FRIDAY, now=now)
    assert failed.missing == [FRIDAY] and not failed.commits
    assert lake.snapshot() == before
    assert lake.load("daily_bars")["source"].to_list() == ["yahoo"]

    trade = {"t": f"{FRIDAY}T21:00:01Z", "p": 10.75, "s": 1000, "x": "N", "c": ["6"]}
    result = Response(200, json.dumps({"trades": {"AAA": [trade]}}).encode())
    earlier = date(2026, 11, 12)
    market.bars[earlier] = {"AAA": 10.5}
    with lake.write("earlier-yahoo") as write:
        write.put(
            "daily_bars",
            pl.DataFrame(
                {
                    "trade_date": [earlier],
                    "symbol": ["AAA"],
                    "close": [10.0],
                    "source": ["yahoo"],
                }
            ),
        )
        write.commit()
    retry = replace_sources(lake, fetcher, roles, FRIDAY, FRIDAY, now=now)
    assert not retry.missing and not retry.failures
    stored = lake.load("daily_bars").sort("trade_date")
    assert stored["trade_date"].to_list() == [earlier, FRIDAY]
    assert set(stored["source"]) == {"alpaca"}
    friday = stored.filter(pl.col("trade_date") == FRIDAY)
    assert friday.select("close", "last", "close_basis").rows() == [
        (10.75, 11.0, "closing_auction")
    ]
    assert lake.load("returns").height == stored.height


def test_uncovered_fetches_tickers_no_interval_covers_on_sessions_already_stored(lake):
    market = Market()
    october, november = date(2026, 10, 30), date(2026, 11, 2)
    market.bars[october] = {"LATER": 10.5}
    update(lake, now=datetime(2026, 11, 14, 12, 0, tzinfo=UTC))
    history = pl.DataFrame(
        {
            "symbol": ["AAA", "GONE", "LATER", "LATER"],
            "start_date": [date(1970, 1, 1), date(1970, 1, 1), date(1970, 1, 1), date(2026, 11, 1)],
            "end_date": [None, date(2026, 10, 30), date(2026, 9, 30), None],
            "security_id": ["US0000001", "US0000002", "US0000003", "US0000004"],
            "basis": ["directory"] * 4,
        }
    )
    # What a run that asked only for tickers in use would have stored.
    seeded = pl.DataFrame(
        {
            "trade_date": [october, october, november],
            "symbol": ["AAA", "GONE", "AAA"],
            "close": [9.0, 9.5, 10.0],
        }
    )
    with lake.write("seed") as write:
        write.replace("security_attributes", history)
        write.put("daily_bars", seeded)
        write.commit()
    market.asked.clear()
    report = backfill(
        lake,
        market.fetcher(lake.root),
        date(2026, 10, 1),
        now=datetime(2026, 11, 14, 12, 0, tzinfo=UTC),
        uncovered=True,
    )
    asked = [
        (query["start"], _last_day(query["end"]).isoformat(), query["symbols"])
        for _, query in market.asked
        if "timeframe" in query
    ]
    # November's stored session is covered by AAA and LATER, so only GONE is asked.
    # October's is covered by AAA and GONE, so only LATER, the earlier holder, is asked.
    assert asked == [("2026-11-02", "2026-11-02", "GONE"), ("2026-10-30", "2026-10-30", "LATER")]
    assert report.missing == []
    assert lake.load("daily_bars").select("trade_date", "symbol", "close").rows() == [
        (october, "AAA", 9.0),
        (october, "GONE", 9.5),
        (october, "LATER", 10.5),
        (november, "AAA", 10.0),
    ]


def test_test_issues_are_not_securities():
    from usequity.symbols import test_issue

    assert test_issue("ZTST")

    for symbol in ("ZZZTS", "ZVZZT", "MTEST.A", "NTEST.C", "ZBZX", "CBO"):
        assert test_issue(symbol) and not plain(symbol), symbol
    for symbol in ("AAPL", "ZTS", "INTT", "TEST", "NTST", "BRK.B"):
        assert not test_issue(symbol), symbol


def test_prices_within_a_tick_agree():
    from usequity.datasets.daily_bars.source import _flag

    bars = pl.DataFrame(
        {
            "trade_date": [FRIDAY] * 4,
            "symbol": ["CUT", "TICK", "OPEN", "BIG"],
            "open": [0.3999, 46.5, 7.85, 889350.0],
            "high": [0.5, 47.0, 8.0, 890000.0],
            "low": [0.3, 46.0, 7.5, 883929.07],
            "close": [0.4, 46.5, 7.9, 887540.0],
            "volume": [1.0] * 4,
            "vwap": [None] * 4,
            "trades": [1] * 4,
        },
        schema=BARS_SCHEMA,
    )
    reference = bars.select("symbol", "open", "high", "low", "close").with_columns(
        pl.Series("open", [0.399999, 46.4999, 7.86, 889350.0]),
        pl.Series("low", [0.3, 46.0, 7.5, 883929.075]),
    )
    flagged = _flag(bars, reference)
    assert flagged.filter(pl.col("flags").list.len() > 0)["symbol"].to_list() == ["OPEN"]


def test_repair_replays_flags_from_the_archive_and_drops_test_issues(lake):
    from usequity.maintenance import repair

    market = Market()
    market.grouped[FRIDAY] = {"AAA": 11.0, "BBB": 11.00001}
    market.bars[FRIDAY] = {"AAA": 11.0, "BBB": 11.0, "ZZZTT": 1.0}
    update(
        lake,
        now=datetime(2026, 11, 14, 12, 0, tzinfo=UTC),
        since=FRIDAY,
        identity=False,
        actions=False,
        fetcher=market.fetcher(lake.root),
    )
    with lake.write("old-rules") as write:
        stored = lake.load("daily_bars").drop("security_id", strict=False)
        extra = stored.head(1).with_columns(symbol=pl.lit("ZZZTT"))
        write.put(
            "daily_bars",
            pl.concat([stored.with_columns(flags=pl.lit(["cross_source_divergence"])), extra]),
        )
        write.commit()
    archive = RawArchive(lake.root)
    request = grouped_request(FRIDAY)
    previous = json.loads(archive.latest("massive", request.key))
    previous["results"].extend([{"T": "NEW", "v": 10}, {"T": "ZTST", "v": 10}])
    archive.put(
        "massive",
        request.key,
        request.url,
        dict(request.params),
        200,
        json.dumps(previous).encode(),
    )
    before = lake.load("daily_bars")
    from usequity.steps import derivations

    done = repair.daily_bars(lake)
    assert not derivations.due(lake, "returns")
    assert done.removed == {"ZZZTT": 1}
    # Every row dropped or changed is kept as it was: the test issue, and both reflagged bars.
    assert done.kept is not None and done.kept.parent == lake.root / repair.REMOVED / "daily_bars"
    kept = pl.read_parquet(done.kept)
    assert done.kept_rows == kept.height == 3
    assert kept.sort("symbol").equals(before.select(kept.columns).sort("symbol"))
    assert done.flags_before == 2 and done.flags_after == 0
    assert done.missing == {FRIDAY: 1}
    assert sorted(lake.load("daily_bars")["symbol"].to_list()) == ["AAA", "BBB"]
    assert repair.daily_bars(lake).commit is None


def test_a_session_marked_lost_is_not_asked_for_until_withdrawn(lake):
    from usequity.services.lost import mark_lost

    market = Market()
    now = datetime(2026, 11, 14, 12, 0, tzinfo=UTC)

    def sync():
        return update(
            lake,
            now=now,
            since=FRIDAY,
            identity=False,
            actions=False,
            fetcher=market.fetcher(lake.root, with_massive=False),
        )

    assert sync().missing == [FRIDAY]
    seen = mark_lost(lake, "daily_bars", FRIDAY, FRIDAY, reason="never served", now=now)
    assert seen.states == {"gap": len(seen.cells)} and seen.cells and not seen.applied
    marked = mark_lost(lake, "daily_bars", FRIDAY, FRIDAY, reason="gone", apply=True, now=now)
    assert marked.applied and marked.cells == seen.cells
    again = mark_lost(lake, "daily_bars", FRIDAY, FRIDAY, reason="gone", now=now)
    assert again.cells == [] and again.states == {"lost": len(seen.cells)}
    assert sync().missing == []
    back = mark_lost(lake, "daily_bars", FRIDAY, FRIDAY, reason=None, withdraw=True, apply=True)
    assert back.cells == seen.cells
    assert sync().missing == [FRIDAY]


def test_the_replay_check_finds_a_published_bar_no_kept_answer_holds(lake):
    from usequity.diagnostics.replay import replay

    market = Market()
    market.grouped[FRIDAY] = {"AAA": 11.0, "BBB": 11.25}
    market.bars[FRIDAY] = {"AAA": 11.0, "BBB": 11.25}
    market.trades = {
        "AAA": [{"t": f"{FRIDAY}T21:00:01Z", "p": 10.75, "s": 9, "x": "N", "c": ["6"]}]
    }
    update(
        lake,
        now=datetime(2026, 11, 14, 12, 0, tzinfo=UTC),
        since=FRIDAY,
        identity=False,
        actions=False,
        fetcher=market.fetcher(lake.root),
    )
    found = {name: (state, detail) for name, state, detail in replay(lake)}
    assert found["replay daily_bars"] == ("ok", "2026-11-13: 2 rows match their kept answers")
    assert found["replay official_closes"] == ("ok", "2026-11-13: 1 rows match their kept answers")
    changed = lake.load("daily_bars").filter(pl.col("symbol") == "BBB")
    with lake.write("tamper") as write:
        write.put("daily_bars", changed.with_columns(high=pl.col("high") + 1))
        write.commit()
    state, detail = {name: (s, d) for name, s, d in replay(lake)}["replay daily_bars"]
    assert state == "fail" and "1 rows differ from every kept answer (2026-11-13 BBB)" in detail


@pytest.mark.parametrize("end", [FRIDAY, MONDAY, date(2026, 11, 17), None])
def test_alpaca_replacement_preserves_every_previous_key(lake, end):
    now = datetime(2026, 11, 18, 12, tzinfo=UTC)
    tuesday = date(2026, 11, 17)
    update(lake, now=now)
    with lake.write("yahoo") as write:
        write.put(
            "security_attributes",
            pl.DataFrame(
                {
                    "symbol": ["AAA", "BBB"],
                    "start_date": [FRIDAY] * 2,
                    "security_id": ["US1", "US2"],
                }
            ),
        )
        write.put(
            "daily_bars",
            pl.DataFrame(
                {
                    "trade_date": [FRIDAY, MONDAY],
                    "symbol": ["AAA"] * 2,
                    "close": [10.0, 11.0],
                    "source": ["yahoo"] * 2,
                }
            ),
        )
        before = write.commit().snapshot
    market = Market()
    market.bars = {FRIDAY: {"AAA": 11.0}, MONDAY: {"BBB": 11.0}, tuesday: {"AAA": 12.0}}
    fetcher = market.fetcher(lake.root, with_massive=False)
    args = (lake, fetcher, roles_for(fetcher), FRIDAY, end)
    if end == MONDAY:
        report = replace_sources(*args, now=now)
        assert report.failures == ["alpaca replacement is missing 1 stored bars: AAA"]
        assert lake.snapshot() == before
    market.bars[MONDAY] = {"AAA": 11.0}
    report = replace_sources(*args, now=now)
    assert not report.failures and not report.missing
    expected = [FRIDAY, MONDAY] if end in (FRIDAY, MONDAY) else [FRIDAY, MONDAY, tuesday]
    assert lake.load("daily_bars")["trade_date"].to_list() == expected
    assert lake.load("daily_bars", snapshot=before)["source"].to_list() == ["yahoo"] * 2


def test_repricing_recovers_after_interruption_and_matches_clean_run(tmp_path, monkeypatch, capsys):
    from usequity import cli
    from usequity.diagnostics.verify import verify
    from usequity.health import Report
    from usequity.sample import build
    from usequity.steps import derivations
    from usequity.steps.run import finish_prices

    def prepare(root):
        lake = build(root)
        with lake.write("source") as write:
            bars = Lake.load(lake, "daily_bars").with_columns(source=pl.lit("alpaca"))
            write.replace("daily_bars", bars)
            write.commit()
        finish_prices(lake, Report())
        assert not derivations.pending(lake)
        return lake

    def backfill_official(lake):
        market = Market()
        trade = {"t": "2024-01-03T21:00:01Z", "x": "N", "p": 10.50, "s": 1000, "c": ["6"]}
        market.trades = {"WIN": [trade]}
        fetcher = market.fetcher(lake.root)
        monkeypatch.setattr(cli, "fetcher_for", lambda _: fetcher)
        monkeypatch.setattr(cli.access, "assignments", lambda _: roles_for(fetcher))
        args = ["--root", str(lake.root), "sync", "--start", "2024-01-03", "--end", "2024-01-03"]
        return cli.main([*args, "--official-closes"])

    def stop_after_prices(*args):
        raise RuntimeError("interrupted after prices")

    def digests(lake):
        checked = verify(lake, snapshot=lake.snapshot())
        return {t.dataset: (t.rows, t.digest) for t in checked.tables}

    # Two lakes built alike, not one copied: on Windows a copied lake reads the original's files.
    clean, lake = prepare(tmp_path / "clean"), prepare(tmp_path / "retry")
    assert digests(clean) == digests(lake)
    with monkeypatch.context() as broken:
        broken.setattr(cli, "finish_prices", stop_after_prices)
        with pytest.raises(RuntimeError, match="interrupted after prices"):
            backfill_official(lake)
    interrupted = lake.snapshot()
    assert derivations.due(lake, "returns")
    assert cli.main(["--root", str(lake.root), "status"]) == 0
    assert "pending rebuild:" in capsys.readouterr().out
    assert "returns inputs" in verify(lake, snapshot=interrupted).failed
    assert backfill_official(lake) == 0
    assert not derivations.pending(lake)
    assert not derivations.due(lake, "returns")
    opts = {"symbols": ["WIN"], "end": "2024-01-04"}
    assert lake.load("daily_bars", **opts)["close"].to_list() == [10, 10.5, 10.404]
    assert lake.load("returns", **opts)["ret"].to_list()[1:] == pytest.approx(
        [0.05, 10.404 / 10.5 - 1]
    )
    before = lake.snapshot()
    assert backfill_official(lake) == 0 and lake.snapshot() == before
    assert "returns inputs" in verify(lake, snapshot=interrupted).failed
    assert backfill_official(clean) == 0
    assert digests(clean) == digests(lake)


def test_price_requests_observe_interior_losses_and_withdrawals(tmp_path, exclude_period):
    from usequity.health import Report
    from usequity.sample import build
    from usequity.steps import bars

    lake = build(tmp_path / "prices")
    market = Market()
    fetcher = market.fetcher(lake.root)
    first, day, last = (date(2024, 1, d) for d in (2, 3, 4))
    with exclude_period(lake, "official_closes", day):
        assert bars.fetch_official_closes(lake, fetcher, Report(), day, day, archive=True) == 0
        assert bars.fetch_official_closes(lake, fetcher, Report(), day, day) == 0
        assert not market.asked
    assert bars.fetch_official_closes(lake, fetcher, Report(), day, day) == 1
    assert market.asked
    market.asked.clear()
    with lake.write("remove") as write:
        write.replace("daily_bars", Lake.load(lake, "daily_bars").clear())
        write.commit()
    with exclude_period(lake, "daily_bars", day):
        bars.backfill(
            lake,
            fetcher,
            Report(),
            roles_for(fetcher),
            first,
            last,
            moment=datetime(2024, 2, 1, tzinfo=UTC),
            uncovered=False,
            progress=lambda _: None,
        )
        assert [(q["start"], _last_day(q["end"])) for _, q in market.asked] == [
            (str(d), d) for d in (first, last)
        ]


@pytest.mark.parametrize("gap", ["bars", "partial", "trades"])
def test_session_gap_reaches_the_journal_before_run_finish_and_clears_on_retry(lake, gap):
    from usequity import cli, health

    market = Market()
    market.grouped[FRIDAY] = {"AAA": 11.0, "BBB": 10.0}
    market.bars[FRIDAY] = {"AAA": 11.0} if gap == "partial" else market.grouped[FRIDAY]
    transport = market.transport

    def missing_batch(url, headers, timeout):
        if urlparse(url).path.endswith("/" + gap):
            return Response(403, b"")
        return transport(url, headers, timeout)

    def sync(recorder=None):
        return update(
            lake,
            now=datetime(2026, 11, 14, 12, tzinfo=UTC),
            since=FRIDAY,
            identity=False,
            actions=False,
            fetcher=market.fetcher(lake.root),
            recorder=recorder,
        )

    market.transport = missing_batch
    journal = health.journal(lake.root)
    with journal.run("update") as recorder:
        report = sync(recorder)
        assert not report.failures and report.missing == [FRIDAY]
        steps = {s["step"]: s for s in journal.steps(recorder.run_id)}
        bars = steps["daily bars"]
        closes = steps["official closes"]
        if gap == "trades":
            assert bars["status"] == "success"
            assert closes["reason"] == "missing_sessions"
        else:
            assert bars["status"] == "degraded" and bars["reason"] == "missing_sessions"
            assert str(FRIDAY) in bars["detail"]
            assert closes["reason"] == "incomplete_bars"
            if gap == "partial":
                assert bars["rows"] > 0 and bars["snapshots"]
            else:
                assert "not fetched" in bars["detail"]
                assert bars["rows"] == 0
        assert closes["status"] == "degraded" and str(FRIDAY) in closes["detail"]
        code = cli._print_report(report)
        assert code == 2
        recorder.finish(health.run_status(code), exit=code, missing=[str(FRIDAY)])
    assert journal.runs(last=1)[0]["status"] == "degraded"

    market.transport = transport
    market.bars[FRIDAY] = market.grouped[FRIDAY]
    recovered = sync()
    assert cli._print_report(recovered) == 0
    assert recovered.outcomes["official closes"].status == "success"  # No closing prints.
    current = sync()
    for name in ("daily bars", "official closes"):
        assert current.outcomes[name].status == "success"
        assert current.outcomes[name].rows == 0


@pytest.mark.parametrize(
    "body",
    [
        b"invalid",
        b'{"results":[]}',
        b'{"results":[{"T":"AAA","v":1}],"resultsCount":2}',
        b'{"results":[{"T":"AAA","v":1}],"next_url":"more"}',
        b'{"results":[{"T":"AAA","v":1,"t":0}]}',
        b'{"results":[{"T":"AAA","v":1},{"T":"AAA","v":1}]}',
        b'{"results":[{"T":"AAA","v":0}]}',
        b'{"results":[{"T":"AAA","v":1}],"status":"NOT_AUTHORIZED"}',
        b'{"results":[{"T":"AAA","v":1}],"adjusted":true}',
    ],
)
def test_incomplete_grouped_session_cannot_prove_coverage(body):
    from equitylake_core.source import FetchError

    from usequity.datasets.daily_bars.massive import GroupedDaily

    with pytest.raises(FetchError):
        GroupedDaily().parse(grouped_request(FRIDAY), body)


def test_no_credentials_provisional_bars_recover_after_lookback(lake):
    from usequity.datasets.daily_bars.coverage import pending
    from usequity.health import Report
    from usequity.steps import bars

    market = Market()
    market.grouped[FRIDAY] = market.bars[FRIDAY] = {"AAA": 11.0}
    market.bars[MONDAY] = {"AAA": 11.25, "NEW": 12.0}
    market.trades["AAA"] = [{"x": "Q", "p": 11.0, "s": 10, "t": "2026-11-16T21:00:01Z", "c": ["6"]}]
    now = datetime(2026, 11, 17, 12, tzinfo=UTC)
    opts = dict(identity=False, actions=False)
    update(
        lake,
        now=datetime(2026, 11, 14, 12, tzinfo=UTC),
        since=FRIDAY,
        fetcher=market.fetcher(lake.root),
        **opts,
    )
    result = update(
        lake, now=now, since=MONDAY, fetcher=market.fetcher(lake.root, with_massive=False), **opts
    )
    assert pending(lake) == {MONDAY: set()}
    assert result.missing == [MONDAY]
    assert str(result.outcomes["daily bars"].status) == "degraded"
    assert str(result.outcomes["official closes"].status) == "degraded"
    # An apparently successful but incomplete snapshot cannot close this debt.
    market.grouped[MONDAY] = {"NEW": 12.0}
    later = datetime(2026, 12, 4, 12, tzinfo=UTC)
    start = date(2026, 11, 24)

    def resume():
        report = Report()
        client = market.fetcher(lake.root)
        bars.fetch_sessions(
            lake, client, report, roles_for(client), start, later, only={MONDAY}, resume=True
        )
        return report

    assert resume().missing == [MONDAY] and pending(lake) == {MONDAY: set()}
    market.grouped[MONDAY] = {"AAA": 11.0, "NEW": 12.0}
    market.asked.clear()
    assert not resume().missing and not pending(lake)
    assert [query["symbols"] for _, query in market.asked if "timeframe" in query] == ["NEW"]
    assert lake.load("daily_bars", start=MONDAY).sort("symbol").select(
        "symbol", "last", "close", "flags"
    ).rows() == [("AAA", 11.25, 11.0, [DIVERGENCE]), ("NEW", 12.0, 12.0, [])]
    assert (
        bars.fetch_official_closes(lake, market.fetcher(lake.root), Report(), start, resume=True)
        == 1
    )
    market.asked.clear()
    assert not resume().commits and not market.asked


def test_grouped_date_is_the_new_york_session_even_at_utc_midnight():
    from equitylake_core.source import FetchError

    from usequity.datasets.daily_bars.massive import GroupedDaily

    stamp = datetime(2026, 12, 10, 1, tzinfo=UTC)
    row = {"T": "AAA", "v": 20, "t": int(stamp.timestamp() * 1000)}
    body = json.dumps({"resultsCount": 1, "results": [row]}).encode()
    source = GroupedDaily()
    assert source.parse(grouped_request(date(2026, 12, 9)), body)["symbol"].to_list() == ["AAA"]
    with pytest.raises(FetchError):
        source.parse(grouped_request(stamp.date()), body)


def test_repair_preserves_unverified_session_and_compares_last_sale(lake):
    from usequity.datasets.daily_bars.coverage import pending
    from usequity.maintenance import repair

    rows = pl.DataFrame(
        [
            dict(
                trade_date=FRIDAY,
                symbol=s,
                open=10.0,
                high=12.0,
                low=9.0,
                close=11.0,
                last=11.25,
                close_basis="official_close",
                volume=100,
                vwap=10.5,
                trades=7,
                source="alpaca",
                flags=[DIVERGENCE],
            )
            for s in ("AAA", "BBB")
        ]
    )
    with lake.write("provisional") as write:
        assert write.put("daily_bars", rows) == 2
        write.partial("daily_bars", [str(FRIDAY)])
        write.commit()
    request = grouped_request(FRIDAY)
    archive = RawArchive(lake.root)

    def store(symbols):
        data = [{"T": s, "v": 100, "o": 10, "h": 12, "l": 9, "c": 11.25} for s in symbols]
        body = json.dumps({"resultsCount": len(data), "results": data}).encode()
        archive.put("massive", request.key, request.url, dict(request.params), 200, body)

    store(["AAA"])
    for only in (True, False):
        result = repair.daily_bars(lake, coverage_only=only)
        assert result.checked_sessions == 0
        assert pending(lake) == {FRIDAY: set()}
        assert lake.load("daily_bars")["flags"].to_list() == [[DIVERGENCE]] * 2
    store(["AAA", "BBB"])
    assert repair.daily_bars(lake).checked_sessions == 1
    assert not pending(lake)
    assert (
        lake.load("daily_bars").select("close", "last", "flags").rows() == [(11.0, 11.25, [])] * 2
    )
