"""Yahoo: the plugin is found, raw prices restored from adjusted ones, a watchlist kept current, and no mixing of sources."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError
from equitylake_core.source import Fetcher, Policy, Response
from usequity_yahoo import PLUGIN
from usequity_yahoo.chart import YahooChart, parse_chart

from usequity import REGISTRY, USLake
from usequity.datasets.daily_bars.spec import GUESSED
from usequity.market import roles
from usequity.plugins import installed, split_answer
from usequity.roles import resolve
from usequity.steps.run import backfill, replace_sources, update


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


def test_the_plugin_is_found_and_fills_its_roles_after_the_built_in_vendors():
    assert installed()["yahoo"] is PLUGIN
    found = roles()
    assert found["daily_bars"][0].candidates == ("alpaca", "yahoo")
    assert found["corporate_actions"][0].candidates == ("massive", "yahoo")


def test_split_adjusted_prices_and_dividends_are_restored():
    body = chart(
        [(D1, 400.0), (D2, 404.0), (D3, 101.0)], splits=[(D3, 4, 1)], dividends=[(D2, 0.96)]
    )
    bars, actions = parse_chart(body, "BRK.B")
    assert bars.select("trade_date", "close", "volume").rows() == [
        (D1, 400.0, 1000.0),
        (D2, 404.0, 1000.0),
        (D3, 101.0, 1000.0),
    ]
    assert bars["flags"].to_list() == [[], [], []]
    split = actions.filter(pl.col("action_type") == "split").row(0, named=True)
    assert (split["split_from"], split["split_to"], split["kind"]) == (1.0, 4.0, "split")
    assert actions.filter(pl.col("action_type") == "cash_dividend")["cash"].to_list() == [0.96]


def test_one_chart_request_carries_bars_and_actions():
    from equitylake_core.source import gather

    body = chart(
        [(D1, 400.0), (D2, 404.0), (D3, 101.0)], splits=[(D3, 4, 1)], dividends=[(D2, 0.96)]
    )
    market = Chart({"BRK-B": body, "GONE": Response(404, b"{}")})
    gaps = pl.DataFrame({"period": ["2026-06-03", "2026-06-03"], "entity": ["BRK.B", "GONE"]})
    gathered = gather(
        market.fetcher(),
        YahooChart({"BRK.B": D1, "GONE": D1}, D3, actions=True),
        gaps,
    )
    assert [symbol for symbol, _period in market.asked] == ["BRK-B", "GONE"]
    assert [exc.status for exc in gathered.failed] == [404]
    bars, actions = split_answer(gathered.rows)
    direct_bars, direct_actions = parse_chart(body, "BRK.B")
    assert bars.select("trade_date", "symbol", "close", "volume", "flags").rows() == (
        direct_bars.select("trade_date", "symbol", "close", "volume", "flags").rows()
    )
    assert actions.select("ex_date", "symbol", "action_type", "kind", "cash").rows() == (
        direct_actions.select("ex_date", "symbol", "action_type", "kind", "cash").rows()
    )


def test_rows_before_a_recent_odd_ratio_event_are_flagged():
    long_ago = [(D1 - timedelta(days=200), 50.0), (D1 - timedelta(days=199), 40.0)]
    recent = [(D1, 40.0), (D4, 37.0)]
    body = chart(
        long_ago + recent,
        splits=[(D1 - timedelta(days=199), 1250, 1000), (D4, 1081, 1000)],
    )
    bars, actions = parse_chart(body, "GE")
    assert bars["close"].to_list() == [50.0, 40.0, 40.0, 37.0]
    assert bars["flags"].to_list() == [[GUESSED]] * 3 + [[]]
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
        answer = self.answers[symbol]
        return answer if isinstance(answer, Response) else Response(200, answer)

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


YAHOO = resolve(roles(), {"alpaca": "no key", "massive": "no key", "sec": "no", "yahoo": ""}, {})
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
    assert lake.load("daily_bars", adjust="qfq")["adj_close"].to_list() == [100.0, 101.0, 101.0]
    # The next run asks only for the last days.
    update(lake, now=NOW, fetcher=market.fetcher(), roles=YAHOO, identity=False)
    # Ten days before the last stored session, not 2016 again.
    first = market.asked[-2][1]
    assert int(first) == int(datetime(2026, 5, 24, tzinfo=UTC).timestamp())


def test_sources_are_not_mixed_until_replaced(lake):
    market = Chart({"BRK-B": chart([(D1, 400.0), (D2, 404.0)])})
    update(lake, now=NOW, fetcher=market.fetcher(), roles=YAHOO, identity=False)
    alpaca = resolve(roles(), {"alpaca": "", "massive": "no", "sec": "no", "yahoo": ""}, {})
    report = update(
        lake, now=NOW, fetcher=market.fetcher(), roles=alpaca, identity=False, actions=False
    )
    assert any("not mixed" in note and "daily_bars" in note for note in report.notes)
    assert set(lake.load("daily_bars")["source"]) == {"yahoo"}
    before = lake.snapshot()
    ordinary_backfill = backfill(lake, market.fetcher(), D1, now=NOW)
    assert ordinary_backfill.failures and lake.snapshot() == before
    # A source that cannot fill the replacement must leave the serving data intact.
    replaced = replace_sources(
        lake, market.fetcher(), alpaca, date(2026, 6, 1), now=NOW, progress=lambda line: None
    )
    assert set(lake.load("daily_bars")["source"]) == {"yahoo"}
    assert lake.snapshot() == before
    assert replaced.failures and not replaced.commits


def test_a_source_switch_publishes_replacement_rows_together(lake):
    from equitylake_core.lake import Lake

    market = Chart({"BRK-B": chart([(D1, 400.0), (D2, 404.0)])})
    update(lake, now=NOW)
    with lake.write("alpaca") as write:
        write.put(
            "daily_bars",
            pl.DataFrame(
                {"trade_date": [D1], "symbol": ["AAA"], "close": [100.0], "source": ["alpaca"]}
            ),
        )
        before = write.commit().snapshot
    replaced = replace_sources(lake, market.fetcher(), YAHOO, D1, now=NOW)
    assert not replaced.failures and not replaced.missing and len(replaced.commits) == 1
    assert Lake.load(lake, "daily_bars", snapshot=before)["symbol"].to_list() == ["AAA"]
    assert lake.load("daily_bars").select("symbol", "source").rows() == [
        ("BRK.B", "yahoo"),
        ("BRK.B", "yahoo"),
    ]


def test_yahoo_switch_rejects_provider_errors_and_incomplete_history_before_retry(lake):
    update(lake, now=NOW)
    rows = pl.DataFrame(
        {"trade_date": [D1, D2], "symbol": ["BRK.B", "BRK.B"], "close": [100.0, 101.0]}
    )
    with lake.write("alpaca") as write:
        write.put("daily_bars", rows.with_columns(source=pl.lit("alpaca")))
        before = write.commit().snapshot

    market = Chart({"BRK-B": Response(503, b"{}")})
    failed = replace_sources(lake, market.fetcher(), YAHOO, D1, D2, now=NOW)
    assert any("503" in failure for failure in failed.failures)
    assert not failed.commits and lake.snapshot() == before

    market.answers["BRK-B"] = chart([(D1, 400.0)])
    partial = replace_sources(lake, market.fetcher(), YAHOO, D1, D2, now=NOW)
    assert partial.failures == ["yahoo replacement is missing 1 stored bars: BRK.B"]
    assert not partial.commits and lake.snapshot() == before

    market.answers["BRK-B"] = chart([(D1, 400.0), (D2, 404.0), (D3, 411.0)])
    retry = replace_sources(lake, market.fetcher(), YAHOO, D1, D2, now=NOW)
    assert not retry.failures and len(retry.commits) == 1
    assert lake.load("daily_bars").select("trade_date", "close").rows() == [
        (D1, 400.0),
        (D2, 404.0),
    ]


def test_source_switch_checks_that_the_serving_snapshot_has_not_changed(lake):
    update(lake, now=NOW)
    bars = pl.DataFrame(
        {"trade_date": [D1], "symbol": ["BRK.B"], "close": [100.0], "source": ["alpaca"]}
    )
    with lake.write("alpaca") as write:
        write.put("daily_bars", bars)
        write.commit()

    def publish_during_staging(_line):
        with lake.write("another-update") as write:
            write.put("daily_bars", bars.with_columns(close=pl.lit(102.0)))
            write.commit()

    market = Chart({"BRK-B": chart([(D1, 400.0)])})
    with pytest.raises(ValueError, match="lake changed during source replacement"):
        replace_sources(
            lake, market.fetcher(), YAHOO, D1, D1, now=NOW, progress=publish_during_staging
        )
    assert lake.load("daily_bars").select("source", "close").rows() == [("alpaca", 102.0)]


@pytest.mark.parametrize("end", [D1, D2, D3, None])
def test_watchlist_replacement_covers_history_and_requested_sessions(lake, end):
    update(lake, now=NOW)
    old = pl.DataFrame({"trade_date": [D1, D2], "symbol": ["BRK.B"] * 2, "close": [100.0, 101.0]})
    with lake.write("alpaca") as write:
        write.put("daily_bars", old.with_columns(source=pl.lit("alpaca")))
        before = write.commit().snapshot
    market = Chart({"BRK-B": chart([(D1, 400.0), (D2, 404.0), (D3, 411.0)])})
    report = replace_sources(lake, market.fetcher(), YAHOO, D1, end, now=NOW)
    assert not report.failures and not report.missing
    expected = [D1, D2] if end in (D1, D2) else [D1, D2, D3]
    assert lake.load("daily_bars")["trade_date"].to_list() == expected
    assert lake.load("daily_bars", snapshot=before)["close"].to_list() == [100, 101]


def test_actions_only_switch_recomputes_returns(lake):
    from usequity.services.lost import mark_lost
    from usequity.steps import derivations

    market = Chart({"BRK-B": chart([(D1, 100.0), (D2, 101.0)], dividends=[(D2, 1.0)])})
    update(lake, now=NOW, fetcher=market.fetcher(), roles=YAHOO, identity=False)
    with lake.write("other-actions") as write:
        write.put(
            "security_attributes",
            pl.DataFrame(
                {
                    "symbol": ["BRK.B"],
                    "security_id": ["US1"],
                    "start_date": [D1],
                }
            ),
        )
        write.replace(
            "corporate_actions",
            lake.load("corporate_actions")
            .drop("security_id", strict=False)
            .with_columns(source=pl.lit("massive"), cash=pl.lit(2.0)),
        )
        write.commit()
    update(lake, now=NOW)
    assert not derivations.due(lake, "returns")
    revision = lake.revisions("daily_bars")[-1]
    # Even an actions-only switch requests adjusted bars. Its staging
    # lake must consult the original lake's exclusions.
    assert mark_lost(lake, "daily_bars", D3, D3, reason="gone", apply=True, now=NOW).applied
    market.asked.clear()
    before = lake.snapshot()
    blocked = replace_sources(lake, market.fetcher(), YAHOO, D1, D3, now=NOW)
    assert blocked.failures and "lost daily_bars" in blocked.failures[0]
    assert not market.asked and lake.snapshot() == before
    # A range that stops before the lost session remains eligible.
    result = replace_sources(lake, market.fetcher(), YAHOO, D1, D2, now=NOW)
    assert not result.failures and not result.missing
    assert lake.revisions("daily_bars")[-1] == revision
    assert lake.load("corporate_actions")["cash"].to_list() == [1.0]
    assert not derivations.due(lake, "adj_factors")
    assert not derivations.due(lake, "returns")
