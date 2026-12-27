"""Realtime quotes: the US session, Alpaca's two feeds, and what the lake adds."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from urllib.parse import parse_qs, urlparse

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError
from equitylake_core.realtime import RealtimeUnavailable, Session, UnknownSymbol
from equitylake_core.source import Fetcher, Policy, Request, Response

from usequity import REGISTRY, USLake
from usequity.calendar import EASTERN
from usequity.realtime import Client
from usequity.realtime.alpaca import DELAYED, LIVE, AlpacaQuoteSource
from usequity.realtime.market import session_at, spelled

FRIDAY, THURSDAY = date(2026, 12, 18), date(2026, 12, 17)


def at(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=EASTERN)


@pytest.mark.parametrize(
    ("moment", "expected"),
    [
        (at(FRIDAY, 3, 59), (THURSDAY, "pre_open")),
        (at(FRIDAY, 4), (FRIDAY, "pre_market")),
        (at(FRIDAY, 9, 30), (FRIDAY, "continuous")),
        (at(FRIDAY, 15, 59), (FRIDAY, "continuous")),
        (at(FRIDAY, 16), (FRIDAY, "post_market")),
        (at(FRIDAY, 20), (FRIDAY, "closed")),
        (at(date(2026, 12, 19), 12), (FRIDAY, "non_trading_day")),
        # The day after Thanksgiving closes at 13:00, and after-hours trading at 17:00.
        (at(date(2026, 11, 27), 13), (date(2026, 11, 27), "post_market")),
        (at(date(2026, 11, 27), 17), (date(2026, 11, 27), "closed")),
        (at(date(2026, 12, 25), 10), (date(2026, 12, 24), "non_trading_day")),
    ],
)
def test_the_session_follows_the_new_york_clock(moment, expected):
    session = session_at(moment)
    assert (session.date, session.state) == expected


def test_a_class_is_spelt_with_a_dot():
    assert [spelled(text) for text in ("brk-b", "BRK/B", " BRK.B ", "aapl")] == [
        "BRK.B",
        "BRK.B",
        "BRK.B",
        "AAPL",
    ]


def _bar(day: date, close: float, volume: int = 1000, vwap: float | None = None) -> dict:
    return {
        "t": f"{day.isoformat()}T05:00:00Z",
        "o": close - 1,
        "h": close + 1,
        "l": close - 2,
        "c": close,
        "v": volume,
        "vw": vwap or close,
    }


def _snapshot(last: float, traded: str, day: date, close: float, prev: float) -> dict:
    return {
        "latestTrade": {"p": last, "t": traded, "s": 100, "x": "V"},
        "dailyBar": _bar(day, close, vwap=close - 0.5),
        "prevDailyBar": _bar(THURSDAY, prev),
    }


def _parse(name: str, body: dict, session: Session) -> pl.DataFrame:
    source = AlpacaQuoteSource(name)
    request = Request(name, "k", "u")
    return source.parse("quote", request, json.dumps(body).encode(), session)


def test_iex_gives_the_live_price_and_nothing_else():
    body = {"ACME": _snapshot(10.5, "2026-12-18T16:00:01.123456789Z", FRIDAY, 10.4, 9.0)}
    row = _parse(LIVE, body, Session(FRIDAY, "continuous")).row(0, named=True)
    assert row == {
        "symbol": "ACME",
        "last": 10.5,
        "quote_time": datetime(2026, 12, 18, 16, 0, 1, 123456, tzinfo=UTC),
        "session_date": FRIDAY,
    }


def test_the_delayed_tape_gives_the_whole_quote_and_leaves_the_previous_close_to_the_market():
    body = {
        "ACME": _snapshot(10.5, "2026-12-18T20:59:00Z", FRIDAY, 10.4, 9.0),
        "GONE": None,
    }
    frame = _parse(DELAYED, body, Session(FRIDAY, "closed"))
    row = frame.row(0, named=True)
    assert frame.height == 1
    assert (row["open"], row["high"], row["low"], row["volume"]) == (9.4, 11.4, 8.4, 1000)
    assert row["avg_price"] == 9.9 and row["amount"] == pytest.approx(9900.0)
    assert row["vendor_prev_close"] == 9.0 and "prev_close" not in frame.columns


def test_before_the_open_the_day_bar_is_the_last_sessions_close():
    body = {"ACME": _snapshot(10.5, "2026-12-18T09:10:00Z", THURSDAY, 9.0, 8.0)}
    row = _parse(DELAYED, body, Session(FRIDAY, "pre_market")).row(0, named=True)
    assert row["vendor_prev_close"] == 9.0
    assert "open" not in row and "volume" not in row


def test_iex_is_asked_only_while_prices_move():
    def source(moment):
        return AlpacaQuoteSource(LIVE, clock=lambda: moment)

    assert source(at(FRIDAY, 11)).covers("quote", "ACME")
    assert source(at(FRIDAY, 18)).covers("quote", "ACME")
    assert not source(at(date(2026, 12, 19), 11)).covers("quote", "ACME")
    assert AlpacaQuoteSource(DELAYED, clock=lambda: at(FRIDAY, 11)).covers("quote", "ACME")


def test_a_minute_line_is_labelled_by_the_minute_each_bar_ends():
    body = {
        "bars": {
            "ACME": [
                {"t": "2026-12-18T14:30:00Z", "c": 10.0, "v": 100, "vw": 10.0},
                {"t": "2026-12-18T14:31:00Z", "c": 11.0, "v": 300, "vw": 12.0},
            ]
        },
        "next_page_token": None,
    }
    source = AlpacaQuoteSource(LIVE)
    frame = source.parse(
        "intraday", Request(LIVE, "k", "u"), json.dumps(body).encode(), Session(FRIDAY, "closed")
    )
    assert frame["minute"].to_list() == [
        datetime(2026, 12, 18, 14, 31, tzinfo=UTC),
        datetime(2026, 12, 18, 14, 32, tzinfo=UTC),
    ]
    assert frame["avg_price"].to_list() == [10.0, pytest.approx((1000 + 3600) / 400)]


class Vendor:
    """Alpaca's two feeds, answering from dictionaries and counting the calls."""

    def __init__(self, iex: dict, sip: dict, bars: dict | None = None):
        self.iex, self.sip, self.bars, self.asked = iex, sip, bars or {}, []

    def __call__(self, url, headers, timeout, body=None):
        query = {key: value[0] for key, value in parse_qs(urlparse(url).query).items()}
        self.asked.append(query.get("feed"))
        if "snapshots" in url:
            book = self.iex if query["feed"] == "iex" else self.sip
            wanted = query["symbols"].split(",")
            answer = {symbol: book[symbol] for symbol in wanted if symbol in book}
        else:
            answer = {"bars": self.bars, "next_page_token": None}
        return Response(200, json.dumps(answer).encode())


def _fetcher(vendor: Vendor) -> Fetcher:
    policy = Policy("alpaca", attempts=1)
    return Fetcher({LIVE: policy, DELAYED: policy}, transport=vendor)


@pytest.fixture
def lake(tmp_path):
    try:
        made = USLake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))
    symbols = ["ACME", "BETA", "GAMA", "APXH"]
    with made.write("seed") as write:
        write.put(
            "security_attributes",
            pl.DataFrame(
                {
                    "symbol": symbols,
                    "start_date": [date(2020, 1, 2)] * 4,
                    "end_date": [None] * 4,
                    "security_id": ["S1", "S2", "S3", "S4"],
                    "name": ["Apex Corp", "Beta Inc.", "Gamma Holdings", "Apex Hotels"],
                    "asset_type": ["CS", "CS", "ETF", "CS"],
                    "exchange": ["XNAS", "XNYS", "ARCX", "XNYS"],
                    "basis": ["directory"] * 4,
                    "start_basis": ["stated"] * 4,
                    "status": ["listed"] * 4,
                    "line": ["regular"] * 4,
                },
                schema_overrides={"end_date": pl.Date},
            ),
        )
        write.put(
            "official_closes",
            pl.DataFrame(
                {
                    "trade_date": [THURSDAY] * 3,
                    "symbol": ["ACME", "BETA", "GAMA"],
                    "price": [1.0, 20.0, 50.0],
                }
            ),
        )
        # ACME goes 1-for-10 today, both vendors agreeing; BETA's vendors disagree;
        # GAMA pays a dollar.
        write.put(
            "corporate_actions",
            pl.DataFrame(
                {
                    "ex_date": [FRIDAY] * 5,
                    "symbol": ["ACME", "ACME", "BETA", "BETA", "GAMA"],
                    "action_type": ["reverse_split"] * 4 + ["cash_dividend"],
                    "seq": [0, 1, 0, 1, 0],
                    "split_from": [10.0, 10.0, 2.0, 3.0, None],
                    "split_to": [1.0, 1.0, 1.0, 1.0, None],
                    "cash": [None, None, None, None, 1.0],
                    "currency": [None, None, None, None, "USD"],
                    "source": ["alpaca", "massive"] * 2 + ["massive"],
                }
            ),
        )
        write.put(
            "shares_outstanding",
            pl.DataFrame(
                {
                    "cik": ["1"],
                    "accession": ["a"],
                    "share_class": ["common"],
                    "filed": [date(2026, 11, 1)],
                    "accepted_at": [datetime(2026, 11, 1, 16, tzinfo=UTC)],
                    "as_of_date": [date(2026, 10, 30)],
                    "shares": [1_000_000],
                    "security_id": ["S1"],
                    "symbol": ["ACME"],
                    "basis": ["cover_symbol"],
                    "flags": [[]],
                },
                schema_overrides={"flags": pl.List(pl.Utf8)},
            ),
        )
        write.commit()
    return made


def _files(root) -> list[str]:
    return sorted(str(path.relative_to(root)) for path in root.rglob("*") if path.is_file())


def test_the_lake_fills_the_previous_close_on_todays_price_level_and_is_not_written(lake):
    live = {
        "ACME": {"latestTrade": {"p": 11.0, "t": "2026-12-18T16:00:00Z"}},
        "BETA": {"latestTrade": {"p": 21.0, "t": "2026-12-18T16:00:00Z"}},
        "GAMA": {"latestTrade": {"p": 51.0, "t": "2026-12-18T16:00:00Z"}},
    }
    vendor = Vendor(live, {})
    # Any first read opens the catalog's reader files; after that, a quote adds nothing.
    lake.load("security_attributes")
    before = _files(lake.root)
    client = Client(lake.root, fetcher=_fetcher(vendor), clock=lambda: at(FRIDAY, 11))
    result = client.quote_with_receipt(["apex corp", "BETA", "gama"])
    frame = result.frame
    assert frame["symbol"].to_list() == ["ACME", "BETA", "GAMA"]
    assert frame["name"].to_list() == ["Apex Corp", "Beta Inc.", "Gamma Holdings"]
    # ACME's 1.00 close is 10.00 after its 1-for-10; BETA's ratio is disputed.
    assert frame["prev_close"].to_list() == [10.0, None, 50.0]
    assert frame["pct_change"].to_list() == [pytest.approx(10.0), None, pytest.approx(2.0)]
    assert frame["total_mcap"].to_list() == [11_000_000.0, None, None]
    assert frame["security_id"].to_list() == ["S1", "S2", "S3"]
    assert result.receipt.session == Session(FRIDAY, "continuous")
    assert result.receipt.precision == {"last": {LIVE: "iex"}}
    assert vendor.asked == ["iex"]
    assert _files(lake.root) == before


def test_a_name_that_fits_two_securities_is_refused_with_both(lake):
    client = Client(lake.root, fetcher=_fetcher(Vendor({}, {})), clock=lambda: at(FRIDAY, 11))
    with pytest.raises(UnknownSymbol) as caught:
        client.quote("apex")
    assert caught.value.candidates == ("ACME Apex Corp", "APXH Apex Hotels")


def test_the_delayed_tape_is_stale_while_the_session_runs(lake):
    sip = {"ACME": _snapshot(11.0, "2026-12-18T15:44:00Z", FRIDAY, 11.0, 0.9)}
    client = Client(lake.root, fetcher=_fetcher(Vendor({}, sip)), clock=lambda: at(FRIDAY, 11))
    row = client.quote("ACME", source=DELAYED).row(0, named=True)
    assert row["is_stale"] is True and row["volume"] == 1000
    # The lake's close wins over the vendor's unadjusted one.
    assert row["prev_close"] == 10.0


def test_a_board_comes_from_the_lakes_listing(lake):
    sip = {
        "ACME": _snapshot(11.0, "2026-12-18T20:59:00Z", FRIDAY, 11.0, 0.9),
        "APXH": _snapshot(5.0, "2026-12-18T20:59:00Z", FRIDAY, 5.0, 4.0),
    }
    vendor = Vendor({}, sip)
    client = Client(lake.root, fetcher=_fetcher(vendor), clock=lambda: at(date(2026, 12, 19), 9))
    frame = client.market(board="all", sort="pct_change")
    assert frame["symbol"].to_list() == ["APXH", "ACME"]
    with pytest.raises(RealtimeUnavailable):
        client.market(board="etf")  # GAMA, which the vendor does not know: never an empty frame
    assert vendor.asked == ["delayed_sip", "delayed_sip"]


def test_without_a_lake_tickers_work_and_names_do_not(tmp_path, monkeypatch):
    monkeypatch.setenv("USEQUITY_ROOT", str(tmp_path / "nowhere"))
    sip = {"ACME": _snapshot(11.0, "2026-12-18T20:59:00Z", FRIDAY, 11.0, 10.0)}
    client = Client(fetcher=_fetcher(Vendor({}, sip)), clock=lambda: at(date(2026, 12, 19), 9))
    row = client.quote("acme").row(0, named=True)
    assert (row["prev_close"], row["name"], row["security_id"]) == (10.0, None, None)
    with pytest.raises(UnknownSymbol):
        client.quote("Acme Corp")
    with pytest.raises(RealtimeUnavailable, match="lake"):
        client.market()


def test_quotes_need_alpaca_credentials(lake):
    with pytest.raises(ValueError, match="Alpaca"):
        Client(lake.root)


def test_the_agent_tools_say_what_is_missing(lake):
    from usequity.mcp.protocol import ToolError
    from usequity.mcp.realtime import tools

    found = tools(lake.root)
    with pytest.raises(ToolError, match="APCA_API_KEY_ID"):
        found["get_quote"](["ACME"])
    with pytest.raises(ToolError, match="board must be"):
        found["get_market_snapshot"](board="otc")


def test_the_quote_command_prints_the_session_and_the_table(lake, capsys, monkeypatch):
    from usequity import cli
    from usequity.realtime import api

    sip = {"ACME": _snapshot(11.0, "2026-12-18T20:59:00Z", FRIDAY, 11.0, 0.9)}
    built = api.Client

    def offline(root=None, **options):
        return built(
            root, fetcher=_fetcher(Vendor({}, sip)), clock=lambda: at(date(2026, 12, 19), 9)
        )

    monkeypatch.setattr(api, "Client", offline)
    monkeypatch.setattr("usequity.realtime.Client", offline)
    assert cli.main(["--root", str(lake.root), "quote", "apex corp", "ACME"]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0] == (
        "session 2026-12-18: non trading day (these prices are not moving now)"
    )
    assert "Apex Corp" in out and "10.00" in out
    assert cli.main(["--root", str(lake.root), "quote"]) != 0
    assert "at least one symbol" in capsys.readouterr().err


def test_the_quote_command_says_when_alpaca_is_not_set_up(lake, capsys):
    from usequity import cli

    assert cli.main(["--root", str(lake.root), "quote", "ACME"]) == 1
    assert "APCA_API_KEY_ID" in capsys.readouterr().err


@pytest.fixture
def bars_lake(lake):
    """The lake with two sessions of bars and an old 2-for-1 of ACME's."""
    wednesday = date(2026, 12, 16)
    with lake.write("bars") as write:
        write.put(
            "daily_bars",
            pl.DataFrame(
                {
                    "trade_date": [wednesday, THURSDAY, wednesday, THURSDAY],
                    "symbol": ["ACME", "ACME", "GAMA", "GAMA"],
                    "open": [2.0, 1.0, 49.0, 50.0],
                    "high": [2.0, 1.0, 49.0, 50.0],
                    "low": [2.0, 1.0, 49.0, 50.0],
                    "close": [2.0, 1.0, 49.0, 50.0],
                    "volume": [5000, 4000, 100, 100],
                    "vwap": [2.0, 1.0, 49.0, 50.0],
                    "trades": [10, 10, 10, 10],
                    "source": ["alpaca"] * 4,
                    "flags": [[]] * 4,
                    "last": [2.0, 1.0, 49.0, 50.0],
                    "close_basis": ["official_close"] * 4,
                },
                schema_overrides={"flags": pl.List(pl.Utf8)},
            ),
        )
        write.put(
            "adj_factors",
            pl.DataFrame(
                {
                    "ex_date": [date(2025, 6, 2)],
                    "symbol": ["ACME"],
                    "price_factor": [0.5],
                    "share_factor": [0.5],
                    "dividend_factor": [1.0],
                    "flags": [[]],
                },
                schema_overrides={"flags": pl.List(pl.Utf8)},
            ),
        )
        write.commit()
    return lake


def _tape() -> Vendor:
    """The consolidated tape at 10:44 on Friday: ACME after its 1-for-10, GAMA ex a dollar."""
    sip = {
        "ACME": _snapshot(11.0, "2026-12-18T15:44:00Z", FRIDAY, 11.0, 1.0),
        "GAMA": _snapshot(49.5, "2026-12-18T15:44:00Z", FRIDAY, 49.5, 50.0),
    }
    return Vendor({}, sip)


def _bars(lake, vendor: Vendor, moment: datetime, **options) -> pl.DataFrame:
    client = Client(lake.root, fetcher=_fetcher(vendor), clock=lambda: moment)
    return client.bars(["ACME", "GAMA"], **options)


def test_include_now_adds_the_session_from_the_tape_and_writes_nothing(bars_lake):
    bars_lake.load("security_attributes")
    before = _files(bars_lake.root)
    vendor = _tape()
    frame = _bars(bars_lake, vendor, at(FRIDAY, 11), include_now=True)
    now = frame.filter(pl.col("origin") == "realtime")
    assert now["symbol"].to_list() == ["ACME", "GAMA"]
    expected = {
        "trade_date": FRIDAY,
        "open": 10.0,
        "high": 12.0,
        "low": 9.0,
        "close": 11.0,
        "volume": 1000,
        "vwap": 10.5,
        "security_id": "S1",
    }
    row = now.row(0, named=True)
    assert {key: row[key] for key in expected} == expected
    assert frame.filter(pl.col("origin") == "lake").height == 4
    assert vendor.asked == ["delayed_sip"]
    assert _files(bars_lake.root) == before


def test_the_live_bar_steps_its_factor_by_the_days_split_and_dividend(bars_lake):
    def live(adjust: str) -> dict:
        frame = _bars(bars_lake, _tape(), at(FRIDAY, 11), adjust=adjust, include_now=True)
        return {
            row["symbol"]: row for row in frame.filter(pl.col("trade_date") == FRIDAY).to_dicts()
        }

    hfq = live("hfq")
    # The old 2-for-1 doubles every later price; today's 1-for-10 takes a tenth of that.
    assert hfq["ACME"]["adj_close"] == pytest.approx(11.0 * 2 / 10)
    assert hfq["ACME"]["adj_volume"] == pytest.approx(1000 * 0.5 * 10)
    assert hfq["ACME"]["adj_is_exact"] is False
    # A dividend moves no split-only factor.
    assert (hfq["GAMA"]["adj_close"], hfq["GAMA"]["adj_is_exact"]) == (49.5, True)
    total = live("total_return")
    assert total["GAMA"]["adj_close"] == pytest.approx(49.5 * 50 / 49)
    assert total["GAMA"]["adj_is_exact"] is False


def test_qfq_anchors_on_the_live_bar(bars_lake):
    frame = _bars(bars_lake, _tape(), at(FRIDAY, 11), adjust="qfq", include_now=True)
    acme = frame.filter(pl.col("symbol") == "ACME").sort("trade_date")
    # Thursday's 1.00 is 10.00 on the level after the 1-for-10, as Friday's 11.00 is.
    assert acme["adj_close"].to_list() == [pytest.approx(20.0), pytest.approx(10.0), 11.0]
    assert acme["adj_volume"].to_list() == [pytest.approx(500), pytest.approx(400), 1000]


def test_include_now_adds_nothing_the_window_or_the_session_leaves_out(bars_lake):
    ended = _bars(bars_lake, _tape(), at(FRIDAY, 11), end=THURSDAY, include_now=True)
    assert ended["origin"].unique().to_list() == ["lake"]
    # Before the open the day bar is Thursday's, which the lake has.
    early = Vendor({}, {"ACME": _snapshot(10.5, "2026-12-18T13:10:00Z", THURSDAY, 1.0, 2.0)})
    frame = _bars(bars_lake, early, at(FRIDAY, 8), include_now=True)
    assert frame.height == 4 and frame["origin"].unique().to_list() == ["lake"]


def test_the_bars_tool_appends_the_session_and_says_so(bars_lake, monkeypatch):
    from usequity.mcp import realtime
    from usequity.mcp.protocol import ToolError
    from usequity.mcp.tools import make

    client = Client(bars_lake.root, fetcher=_fetcher(_tape()), clock=lambda: at(FRIDAY, 11))
    monkeypatch.setitem(realtime._held, bars_lake.root, client)
    query_bars = make(bars_lake.root)["query_bars"]
    payload = query_bars(symbols=["ACME"], adjust="hfq", include_now=True)
    assert payload["realtime_rows"] == 1 and "origin" in payload["columns"]
    with pytest.raises(ToolError, match="universe"):
        query_bars(symbols=["ACME"], universe="liquid", include_now=True)
    with pytest.raises(ToolError, match="needs symbols"):
        query_bars(include_now=True)
