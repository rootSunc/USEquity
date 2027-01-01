"""Offline checks for the independent, local price and volume reader."""

from __future__ import annotations

import json
import sys
from datetime import UTC, date, datetime, timedelta
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import pytest
from equitylake_core.source import Fetcher, Policy, Response

from usequity import schedule
from usequity.calendar import EASTERN, sessions
from usequity.monitor import __main__ as monitor
from usequity.monitor import checks, feeds, service

DAY = date(2026, 12, 21)
SESSION = sessions(DAY, DAY)[0]
DUE = datetime(2026, 12, 22, 12, 30, tzinfo=UTC)
BASE = dict(o=12, h=14, l=11, c=13, n=4, v=10)
ROW = dict(open=12, high=14, low=11, last=13, flags=[], source="alpaca")


def feed(answer):
    def send(url, headers, timeout):
        return Response(200, json.dumps(answer(parse_qs(urlsplit(url).query))).encode())

    return Fetcher({k: Policy(k) for k in ("alpaca", "massive")}, transport=send)


def tick(price, condition, ident, *, size=1):
    return dict(
        t="2026-12-21T20:42:59.999999999Z", x="D", i=ident, z="A", p=price, c=condition, s=size
    )


def test_same_price_tolerance_and_last_not_official_close():
    assert not checks.prices({"ABC": dict(ROW, close=0)}, {"ABC": dict(BASE, h=14.0001)})["fields"]
    assert not checks.differs(500000.004, 500000)
    got = checks.prices({"ABC": ROW}, {"ABC": dict(BASE, h=14.0002, c=12)})
    assert got["missing_flags"] == ["ABC"] and got["counts"] == {"high": 1, "last": 1}
    stale = checks.prices({"ABC": dict(ROW, flags=[checks.DIVERGENCE])}, {"ABC": BASE})
    assert stale["stale_flags"] == ["ABC"]


@pytest.mark.parametrize("reference", [{}, {"XYZ": BASE}])
def test_unpaired_universe_is_not_clear(reference):
    with pytest.raises(feeds.Incomplete):
        checks.prices({"ABC": ROW}, reference)


def test_ticks_are_paged_and_counted_by_their_own_conditions():
    def reply(params):
        assert params["start"] == ["2026-12-21T20:42:00Z"]
        assert params["end"] == ["2026-12-21T20:42:59.999999999Z"]
        assert params["asof"] == ["-"] and params["feed"] == ["sip"]
        if "timeframe" in params:
            assert params["adjustment"] == ["raw"]
            return dict(bars={"ABC": [dict(BASE, t="2026-12-21T20:42:00Z")]}, next_page_token=None)
        if "page_token" not in params:
            return dict(
                trades={"ABC": [tick(12, [], 1, size=7), tick(14, [], 2)]}, next_page_token="next"
            )
        return dict(
            trades={
                "ABC": [
                    tick(11, [], 3),
                    tick(13, [], 4),
                    tick(25, ["I"], 5),
                    tick(42, ["9"], 6),
                    tick(52, ["Q"], 7),
                    tick(43, ["M"], 8),
                ],
                "DEF": [tick(55, ["I"], 1)],
            },
            next_page_token=None,
        )

    result = checks.volume(feed(reply), ["ABC", "DEF", "XYZ"], SESSION)
    assert result["trade_delta"] == result["volume_delta"] == 1
    assert result["differences"][0]["d_one_share_odd_lots"] == 1
    assert result["compared"] == result["trades_only"] == result["neither"] == 1
    assert not result["ohlc_mismatch"] and not result["eligible_without_bar"]


@pytest.mark.parametrize("token", ["same", None])
def test_bad_pages_never_count_as_good_minutes(token):
    client = feed(lambda _: dict(bars={}, next_page_token=token) if token else {"bars": {}})
    with pytest.raises(feeds.Incomplete):
        checks.volume(client, ["ABC"], SESSION)


def test_short_session_does_not_invent_zero_volume():
    short = date(2026, 11, 27)
    assert not checks.volume(None, ["ABC"], sessions(short, short)[0])["applicable"]


@pytest.mark.parametrize("month,day,hour", [(7, 6, 11), (12, 21, 12)])
def test_schedule_is_in_new_york(month, day, hour):
    start = date(2026, month, day)
    due = datetime(2026, month, day + 1, hour, 30, tzinfo=UTC)
    assert not service.owed(start, due - timedelta(seconds=1))
    assert service.owed(start, due)[0].day == start


def test_monitor_has_a_separate_timer(tmp_path):
    timer = service.timer(tmp_path, DAY)
    assert timer.name != schedule.timer(tmp_path).name
    assert timer.argv[-3:] == ["tick", "--since", str(DAY)]
    assert timer.stdout != tmp_path / schedule.LOG


def test_monitor_avoids_disposable_interpreters(tmp_path):
    assert service.interpreter_error(sys.executable) is None
    missing = tmp_path / "missing"
    assert "missing" in service.interpreter_error(str(missing))
    cached = tmp_path / "tool-pins/usequity/123456789abc/usequity/bin/python"
    cached.parent.mkdir(parents=True)
    try:
        cached.symlink_to(sys.executable)
        alias = tmp_path / "alias"
        alias.symlink_to(cached.parent, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")
    for path in (cached, alias / "python"):
        assert "upgrades" in service.interpreter_error(str(path))


def test_monitor_refuses_cached_install_before_changing_scheduler(tmp_path, monkeypatch):
    (tmp_path / "catalog.sqlite").touch()
    cached = tmp_path / "tool-pins/usequity/123456789abc/usequity/bin/python"
    cached.parent.mkdir(parents=True)
    cached.touch(mode=0o700)
    task = service.timer(tmp_path, DAY)
    task.argv[0] = str(cached)
    install = Mock()
    monkeypatch.setattr(task, "install", install)
    monkeypatch.setattr(monitor, "timer", lambda *args: task)
    monkeypatch.setattr(
        sys, "argv", ["monitor", "--root", str(tmp_path), "install", "--since", str(DAY)]
    )
    with pytest.raises(SystemExit) as exc:
        monitor.main()
    assert exc.value.code == 2
    install.assert_not_called()
    assert not (tmp_path / service.DIRECTORY).exists()


def test_registered_monitor_with_missing_python_is_unhealthy(tmp_path, monkeypatch, capsys):
    (tmp_path / "catalog.sqlite").touch()
    folder = tmp_path / service.DIRECTORY
    folder.mkdir(parents=True)
    service.save(folder / "latest.json", {"status": "clear"})
    task = service.timer(tmp_path, DAY)
    registered = [str(tmp_path / "gone"), *task.argv[1:]]
    monkeypatch.setattr(task, "installed_argv", lambda: registered)
    monkeypatch.setattr(
        task, "observe", lambda: dict(installed=True, active=True, owned=True, matches=True)
    )
    monkeypatch.setattr(monitor, "timer", lambda *args: task)
    monkeypatch.setattr(monitor, "owed", lambda *args: [])
    monkeypatch.setattr(sys, "argv", ["monitor", "--root", str(tmp_path), "status"])
    assert monitor.main() == 2
    result = json.loads(capsys.readouterr().out)
    assert "missing" in result["timer"]["interpreter_error"]
    assert result["outstanding"] == []
    registered[0] = sys.executable
    assert monitor.main() == 0
    assert "interpreter_error" not in json.loads(capsys.readouterr().out)["timer"]


def test_premarket_is_not_the_first_regular_minute(monkeypatch):
    def minutes(client, day, s):
        return {k: dict(BASE, h=15) for k in ["09:28", "09:31", "15:42"]}

    def window(client, s, start, stop):
        assert start.astimezone(EASTERN).strftime("%H:%M") == "09:28"
        assert stop.astimezone(EASTERN).strftime("%H:%M") == "09:32"
        yield "ABC", "09:28", BASE, [tick(15, ["T"], 1)]
        yield "ABC", "09:31", BASE, [tick(15, ["I"], 2)]

    monkeypatch.setattr(feeds, "minutes", minutes)
    monkeypatch.setattr(feeds, "window", window)
    p = checks.prices({"ABC": ROW}, {"ABC": dict(BASE, h=15)})
    overlap = {"ABC": {}}
    checks.opening(None, SESSION, p, overlap)
    assert p["opening_fields"] == p["preopen_fields"] == 1
    assert p["first_minutes"] == {"09:31": 1}
    assert p["opening_check"]["ineligible_only"] == 1
    assert p["preopen_comparable"] == 1
    assert p["fields"][0]["window"]["09:31"]["daily_price_eligible"] == 0
    assert overlap["ABC"]["reference_trades"] == 4


def test_monitor_retries_and_never_treats_an_alert_as_a_gap(tmp_path, monkeypatch):
    calls = []

    def inspect(lake, session, client, report):
        calls.append(session.day)
        if len(calls) == 1:
            raise RuntimeError("sensitive content")
        report.update(
            prices=checks.prices({"ABC": ROW}, {"ABC": dict(BASE, h=15)}),
            volume={"applicable": False, "differences": []},
        )

    monkeypatch.setattr(service.jobs, "active", lambda _: [])
    monkeypatch.setattr(service, "open_lake", lambda _: None)
    monkeypatch.setattr(checks, "inspect", inspect)

    def run(now):
        return service.tick(tmp_path, DAY, now, client=object())

    assert run(DUE - timedelta(seconds=1)) is None
    assert run(DUE)["status"] == "incomplete"
    folder = tmp_path / service.DIRECTORY
    path = folder / f"{DAY}.json"
    assert not path.exists()
    retry = folder / f"{DAY}.retry"
    assert "sensitive" not in retry.read_text()
    later = json.loads(retry.read_bytes())
    later["retry_after"] = (DUE + timedelta(minutes=30)).isoformat()
    service.save(retry, later)
    assert run(DUE + timedelta(minutes=29)) is None
    assert run(DUE + timedelta(minutes=30))["status"] == "alert"
    assert path.is_file() and not retry.exists()
    assert run(DUE + timedelta(hours=1)) is None
    assert calls == [DAY, DAY]
    assert run(DUE + timedelta(days=2))["day"] == "2026-12-22"
    assert run(DUE + timedelta(days=2))["day"] == "2026-12-23"
    assert not (tmp_path / schedule.CLAIMS).exists()


def test_reference_truncation_or_adjustment():
    for adjusted, count in [(True, 0), (False, 1)]:

        def reply(params, adjusted=adjusted, count=count):
            return dict(adjusted=adjusted, status="OK", ticker="ABC", resultsCount=count)

        with pytest.raises(feeds.Incomplete):
            feeds.minutes(feed(reply), DAY, "ABC")


def test_no_gap_or_false_alert_on_a_clean_session():
    report = dict(prices=checks.prices({"ABC": ROW}, {"ABC": BASE}), volume={"differences": []})
    assert not checks.alerted(report)
    # 1-share TRF ('D') odd-lot prints and minor sub-round-lot odd-lot deltas stay clear.
    report["volume"]["differences"] = [
        dict(
            symbol="ABC",
            trade_delta=2,
            volume_delta=2.0,
            bar_trades=80,
            bar_volume=1172,
            d_one_share_odd_lots=17,
        ),
        dict(
            symbol="MU",
            trade_delta=4,
            volume_delta=22.0,
            bar_trades=1632,
            bar_volume=48597,
            d_one_share_odd_lots=186,
        ),
    ]
    assert not checks.alerted(report)
    assert checks.material_volume_differences(report["volume"]) == []
    # Material volume discrepancies (>= 100 shares, > 0.5%, or negative) still alert.
    for material in (
        dict(
            symbol="BIG",
            trade_delta=2,
            volume_delta=100.0,
            bar_trades=500,
            bar_volume=50000,
            d_one_share_odd_lots=5,
        ),
        dict(
            symbol="PCT",
            trade_delta=1,
            volume_delta=10.0,
            bar_trades=50,
            bar_volume=500,
            d_one_share_odd_lots=0,
        ),
        dict(
            symbol="NEG",
            trade_delta=-1,
            volume_delta=-1.0,
            bar_trades=50,
            bar_volume=5000,
            d_one_share_odd_lots=5,
        ),
    ):
        report["volume"]["differences"] = [material]
        assert checks.alerted(report)
    report["volume"]["differences"] = []
    report["volume"]["ohlc_mismatch"] = ["ABC"]
    assert checks.alerted(report)


def test_exclude_overnight_and_reject_wrong_date():
    def ms(days, hour):
        return int(datetime(2026, 12, days, hour, tzinfo=EASTERN).timestamp() * 1000)

    def reply(params):
        return dict(
            adjusted=False,
            status="DELAYED",
            ticker="ABC",
            resultsCount=2,
            results=[dict(BASE, t=ms(20, 21)), dict(BASE, t=ms(21, 10))],
        )

    assert list(feeds.minutes(feed(reply), DAY, "ABC")) == ["10:00"]

    def wrong(params):
        return dict(
            adjusted=False,
            status="DELAYED",
            ticker="ABC",
            resultsCount=1,
            results=[dict(BASE, t=ms(20, 10))],
        )

    with pytest.raises(feeds.Incomplete):
        feeds.minutes(feed(wrong), DAY, "ABC")


@pytest.mark.parametrize("other", ["N", "Q"])
def test_sip_trade_number_is_local_to_a_reporting_facility(other):
    def reply(params):
        if "timeframe" in params:
            return dict(bars={"ABC": [dict(BASE, t="2026-12-21T20:42:00Z")]}, next_page_token=None)
        return dict(
            trades={"ABC": [dict(tick(12, [], 1), f="N"), dict(tick(13, [], 1), f=other)]},
            next_page_token=None,
        )

    if other == "N":
        with pytest.raises(feeds.Incomplete, match="duplicate SIP trade"):
            checks.volume(feed(reply), ["ABC"], SESSION)
    else:
        assert checks.volume(feed(reply), ["ABC"], SESSION)["tick_count"] == 2


def test_scheduled_pass_refuses_unfinished_days(tmp_path, monkeypatch):
    class SourceLake:
        def snapshot(self):
            return 7

    monkeypatch.setattr(service.jobs, "active", lambda _: [])
    monkeypatch.setattr(service, "open_lake", lambda _: SourceLake())
    monkeypatch.setattr(checks, "pending", lambda _: {DAY: set()})
    result = service.tick(tmp_path, DAY, DUE, client=object())
    assert result["status"] == "incomplete" and "incomplete" in result["error"]
    assert not (tmp_path / service.DIRECTORY / f"{DAY}.json").exists()
