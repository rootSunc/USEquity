"""A daily publication records when a session's rows first reached the lake."""

from __future__ import annotations

from datetime import date

import polars as pl
import pytest
from equitylake_core.arrivals import recorded
from equitylake_core.extensions import ExtensionUnavailableError
from equitylake_core.lake import Lake

from usequity.market import REGISTRY

FRIDAY, MONDAY = date(2026, 11, 13), date(2026, 11, 16)


@pytest.fixture
def lake(tmp_path):
    try:
        return Lake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))


def _bars(day: date, symbol: str = "AAA") -> pl.DataFrame:
    return pl.DataFrame(
        {
            "trade_date": [day],
            "symbol": [symbol],
            "open": [10.0],
            "high": [12.0],
            "low": [9.0],
            "close": [10.5],
            "volume": [100],
            "vwap": [10.4],
            "trades": [7],
            "source": ["alpaca"],
            "flags": [[]],
            "last": [10.5],
            "close_basis": ["last_sale"],
        }
    )


def test_a_later_session_is_an_arrival_and_an_earlier_rewrite_is_not(lake):
    with lake.write("friday") as write:
        write.put("daily_bars", _bars(FRIDAY))
        write.commit()
    with lake.write("rewrite") as write:
        write.put("daily_bars", _bars(date(2026, 11, 12)))
        write.commit()
    with lake.write("monday") as write:
        write.put("daily_bars", _bars(MONDAY))
        write.commit()

    with lake.catalog() as catalog:
        rows = recorded(catalog).sort("period")
    assert rows.select("dataset", "period", "baseline", "run").rows() == [
        ("daily_bars", "2026-11-13", True, "friday"),
        ("daily_bars", "2026-11-16", False, "monday"),
    ]


def test_readiness_joins_by_snapshot_and_keeps_superseded_empty_answers(lake, monkeypatch, capsys):
    import json
    from datetime import UTC, datetime

    from equitylake_core import lake as core_lake
    from equitylake_core.app.steps import Outcome

    from usequity import health
    from usequity.cli import main

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return at.astimezone(tz)

    monkeypatch.setattr(core_lake, "datetime", Clock)
    at = datetime(2026, 11, 14, 11, 30, tzinfo=UTC)
    with lake.write("baseline") as write:
        write.put("daily_bars", _bars(FRIDAY))
        write.commit()
    at = datetime(2026, 11, 17, 8, 15, tzinfo=UTC)
    with lake.write("empty") as write:
        write.empty("daily_bars", [str(MONDAY), (str(MONDAY), "AAA")])
        write.commit()
    at = datetime(2026, 11, 17, 11, 38, tzinfo=UTC)
    with lake.write("daily-20261116") as write:
        write.put("daily_bars", _bars(MONDAY))
        write.complete("daily_bars", [str(MONDAY)])
        commit = write.commit()
    log = health.journal(lake.root)
    log.record("sync", "update", started_at="2026-11-17T11:31:00+00:00", status="success")
    log.record_step(
        "sync",
        "daily bars",
        Outcome.success(rows=1, snapshots=[commit.snapshot]),
        started_at="2026-11-17T11:37:00+00:00",
    )
    assert main(["--root", str(lake.root), "readiness", "report"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["snapshot"] == lake.snapshot() == commit.snapshot
    assert report["keep"] == "06:30"
    data = report["datasets"]["daily_bars"]
    assert data["counts"] == {"baseline": 1, "normal": 1}
    assert data["empty_attempts"] == 1
    assert data["arrivals"][1]["last_empty"] == "2026-11-17T03:15:00-05:00"
    assert data["normal_publication"]["p90"] == "T+1 06:38:00"
    assert data["independent"]["first_success"]["p90"] is None


def test_new_york_replay_and_utc_produce_the_same_retry_plan(lake):
    from datetime import UTC, datetime, timedelta

    from usequity import health
    from usequity.calendar import EASTERN, sessions

    session = sessions(MONDAY, MONDAY)[0]
    with lake.write("calendar") as write:
        write.put(
            "trading_calendar",
            pl.DataFrame(
                {
                    "trade_date": [MONDAY],
                    "open_at": [session.open_at],
                    "close_at": [session.close_at],
                    "early_close": [False],
                }
            ),
        )
        write.empty("official_closes", [str(MONDAY)])
        write.commit()
    boundary = session.close_at.astimezone(EASTERN) + health.SETTLE
    assert health.final_session(lake, boundary - timedelta(seconds=1)) is None
    assert health.final_session(lake, boundary) == MONDAY
    at = datetime(2026, 11, 17, 6, 30, tzinfo=EASTERN)

    def plan(at):
        return health.coverage(
            lake, now=at, start=MONDAY, datasets=("daily_bars", "official_closes")
        )

    local = plan(at)
    assert local.counts() == plan(at.astimezone(UTC)).counts()
    assert local.counts()["daily_bars"]["gap"] == 1
    with pytest.raises(ValueError, match="time zone"):
        health.final_session(lake, at.replace(tzinfo=None))
