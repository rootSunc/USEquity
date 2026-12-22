"""Kept, absent, intentionally omitted and incomplete answers are distinguishable."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, date, datetime

import polars as pl
import pytest
from equitylake_core.app.serve import create_app
from equitylake_core.extensions import ExtensionUnavailableError
from equitylake_core.raw import RawArchive
from httpx import ASGITransport, AsyncClient

from usequity import REGISTRY, USLake, console, replay, sql, verify
from usequity.datasets.corporate_actions.alpaca import parse_actions
from usequity.datasets.corporate_actions.source import number
from usequity.datasets.daily_bars.alpaca import parse_bars
from usequity.steps.bars import record_trades

D1, D2 = date(2026, 6, 1), date(2026, 6, 2)


@pytest.fixture
def lake(tmp_path):
    try:
        return USLake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))


def _put(lake, key, body, symbols="AAA"):
    return RawArchive(lake.root).put(
        "alpaca", key, "https://example.test", {"symbols": symbols}, 200, json.dumps(body).encode()
    )


def _bar(day):
    return {"t": f"{day}T04:00:00Z", "o": 10, "h": 12, "l": 9, "c": 11, "v": 100, "n": 7}


def _publish(lake, day, symbols):
    body = {"bars": {symbol: [_bar(day)] for symbol in symbols}}
    bars = parse_bars(json.dumps(body).encode()).with_columns(
        source=pl.lit("alpaca"), last=pl.col("close")
    )
    with lake.write("bars") as write:
        write.put("daily_bars", bars)
        write.commit()
    return body


def _rows(lake):
    with sql.views(lake) as found:
        return {(row["dataset"], row["date"]): row for row in replay.inspect(lake, found)}


def test_removed_day_is_named_in_report_and_console_does_not_relabel_old_checks(lake):
    for day in (D1, D2):
        _put(lake, f"bars/{day}/{day}/0", _publish(lake, day, ["AAA"]))
        trades = {"AAA": [{"t": f"{day}T20:00:01Z", "p": 11, "s": 9, "x": "N", "c": ["6"]}]}
        kept = _put(lake, f"trades/{day}/{day}/0", {"trades": trades})
        with lake.write("closes") as write:
            write.put(
                "official_closes",
                pl.DataFrame(
                    {
                        "trade_date": [day],
                        "symbol": ["AAA"],
                        "price": [11.0],
                        "size": [9.0],
                        "basis": ["closing_auction"],
                        "venue": ["N"],
                        "source": ["alpaca"],
                        "at": [datetime(day.year, day.month, day.day, 20, 0, 1, tzinfo=UTC)],
                    }
                ),
            )
            record_trades(write, [str(day)], archive=True)
            write.commit()
    assert all(r["state"] == "ok" and r["compared"] == 1 for r in _rows(lake).values())
    (lake.root / kept.payload_path).unlink()
    result = verify.verify(lake)
    verify.save(result, lake.root)
    saved = verify.saved(lake.root)
    assert saved["snapshot_gap"] == 0 and not saved["stale"]
    assert saved["replay"] == result.replay
    closes = [r for r in result.replay if r["dataset"] == "official_closes"]
    assert [(r["source"], r["date"], r["status"], r["compared"]) for r in closes] == [
        ("alpaca", str(D1), "replayed", 1),
        ("alpaca", str(D2), "missing", 0),
    ]
    check = next(c for c in result.checks if c.name == "replay official_closes")
    assert check.state == "warn" and f"{D2}: skipped (missing payload)" in check.detail
    transport = ASGITransport(app=create_app(console.build(lake.root)))

    async def get(path):
        async with AsyncClient(transport=transport, base_url="http://localhost") as client:
            response = await client.get(path)
            response.raise_for_status()
            return response.json()

    assert asyncio.run(get("/api/checks"))["snapshot"] == result.snapshot
    with lake.write("newer") as write:
        write.complete("official_closes", [str(D1)])
        write.commit()
    health = asyncio.run(get("/api/health"))
    assert "last check" in health["warning_checks"] and health["verdict"] != "ok"
    assert health["checked_snapshot"] == result.snapshot < health["snapshot"]
    assert datetime.fromisoformat(health["checked_at"]) == result.at
    report = asyncio.run(get("/api/checks"))
    warning = next(c for c in report["checks"] if c["name"] == "last check")
    assert "stale" in warning["detail"] and "gap 1" in warning["detail"]
    assert report["snapshot"] == result.snapshot


def test_partial_requests_do_not_hide_mismatches_and_backfill_requires_evidence(lake):
    _publish(lake, D1, ["AAA", "BBB"])
    _put(lake, f"bars/{D1}/{D1}/0", {"bars": {"AAA": [_bar(D1)]}})
    _put(lake, f"bars/{D1}/{D1}/1", {"bars": {}, "next_page_token": "lost"}, "BBB")
    with lake.write("backfill") as write:
        record_trades(write, [str(D1)], archive=False)
        write.commit()
    rows = _rows(lake)
    bars = rows["daily_bars", str(D1)]
    assert (bars["status"], bars["state"], bars["stored"], bars["compared"]) == (
        "partial",
        "warn",
        2,
        1,
    )
    assert "incomplete pagination" in bars["detail"]
    assert rows["official_closes", str(D1)]["status"] == "not_required"
    changed = (
        lake.load("daily_bars")
        .drop("security_id")
        .filter(pl.col("symbol") == "AAA")
        .with_columns(high=13.0)
    )
    with lake.write("changed") as write:
        write.put("daily_bars", changed)
        record_trades(write, [str(D1)], archive=True)
        write.commit()
    rows = _rows(lake)
    assert rows["daily_bars", str(D1)]["state"] == "fail"
    assert rows["official_closes", str(D1)]["status"] == "missing"


def test_action_ex_date_is_checked_without_bars_and_without_cross_source_fields(lake):
    body = {
        "corporate_actions": {
            "forward_splits": [{"symbol": "AAA", "ex_date": str(D1), "old_rate": 1, "new_rate": 2}]
        }
    }
    # An announced event withdrawn in the refreshed window is no longer owed.
    old = body["corporate_actions"]["forward_splits"][0]
    archive = RawArchive(lake.root)
    archive.put(
        "alpaca",
        f"actions/{D1}/{D2}",
        "https://example.test",
        {},
        200,
        json.dumps({"corporate_actions": {"forward_splits": [dict(old, symbol="BBB")]}}).encode(),
        fetched_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    _put(lake, f"actions/{D1}/{D2}", body)
    actions = number(parse_actions(json.dumps(body).encode()).with_columns(source=pl.lit("alpaca")))
    with lake.write("splits") as write:
        write.replace("corporate_actions", actions)
        write.commit()
    event = _rows(lake)["corporate_actions", str(D1)]
    assert event["state"] == "ok" and event["compared"] == 1
    with lake.write("changed") as write:
        write.replace("corporate_actions", actions.with_columns(split_to=3.0))
        write.commit()
    assert _rows(lake)["corporate_actions", str(D1)]["state"] == "fail"
