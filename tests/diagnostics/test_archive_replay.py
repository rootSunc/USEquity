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

from usequity import REGISTRY, USLake, console
from usequity.datasets.corporate_actions.alpaca import parse_actions
from usequity.datasets.corporate_actions.source import number
from usequity.datasets.daily_bars.alpaca import parse_bars
from usequity.datasets.daily_bars.massive import grouped_request
from usequity.datasets.securities.vendors.massive import listing_request
from usequity.diagnostics import replay, verify
from usequity.query import sql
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


def _reference(lake, request, rows):
    return RawArchive(lake.root).put(
        request.source,
        request.key,
        request.url,
        dict(request.params),
        200,
        json.dumps({"status": "OK", "results": rows}).encode(),
    )


def test_replay_needs_independent_session_listing_and_still_compares_the_print(lake):
    _publish(lake, D1, ["AAA"])
    trade = {"t": f"{D1}T20:00:01Z", "p": 11, "s": 0, "x": "P", "c": ["M"]}
    trades = {"AAA": [trade, dict(trade, x="Q", p=12)]}
    _put(lake, f"trades/{D1}/{D1}/0", {"trades": trades})
    close = pl.DataFrame(
        {
            "trade_date": [D1],
            "symbol": ["AAA"],
            "price": [11.0],
            "size": [None],
            "basis": ["official_close"],
            "venue": ["P"],
            "source": ["alpaca"],
            "at": [datetime(2026, 6, 1, 20, 0, 1, tzinfo=UTC)],
        }
    )
    with lake.write("repaired") as write:
        write.put("official_closes", close)
        write.commit()
    key = "official_closes", str(D1)
    record = dict(ticker="AAA", market="stocks", locale="us", active=True, primary_exchange="ARCX")
    _reference(lake, listing_request(D2, "AAA"), [record])
    _reference(lake, listing_request(D1, "AAA"), [dict(record, ticker="BBB")])
    assert _rows(lake)[key]["state"] == "fail"
    _reference(lake, listing_request(D1, "AAA"), [record])
    assert _rows(lake)[key]["state"] == "ok"
    with lake.write("changed") as write:
        write.put("official_closes", close.with_columns(price=12.0, venue=pl.lit("Q")))
        write.commit()
    assert _rows(lake)[key]["state"] == "fail"
    _reference(lake, listing_request(D1, "AAA"), [dict(record, primary_exchange="XNAS")])
    assert "no kept answer" in _rows(lake)[key]["detail"]


def test_zero_trade_placeholders_need_a_complete_reference_and_both_zero_counts(lake):
    body = _publish(lake, D1, ["AAA"])
    zero = dict(_bar(D1), n=0, v=0)
    body["bars"]["BBB"] = [zero]
    key = "daily_bars", str(D1)
    _put(lake, f"bars/{D1}/{D1}/0", body, "AAA,BBB")
    assert _rows(lake)[key]["state"] == "warn"
    request = grouped_request(D1)
    _reference(lake, request, [{"T": "OTHER", "v": 11}])
    assert _rows(lake)[key]["state"] == "warn"
    _reference(lake, request, [{"T": "AAA", "v": 100}, {"T": "BBB", "v": 0}])
    row = _rows(lake)[key]
    assert row["state"] == "ok" and "1 zero-trade" in row["detail"]
    # Positive volume, positive trades, unknown counts, and a real second-source bar.
    rest = {"CCC": [dict(zero, v=1)], "DDD": [dict(zero, n=1)], "EEE": [dict(zero, n=None)]}
    _put(lake, f"bars/{D1}/{D1}/1", {"bars": rest}, "CCC,DDD,EEE")
    _reference(lake, request, [{"T": "AAA", "v": 100}, {"T": "BBB", "v": 7}])
    row = _rows(lake)[key]
    assert row["state"] == "warn" and "4 answered rows not published" in row["detail"]


def test_zero_volume_already_published_still_has_to_match(lake):
    body = {"bars": {"AAA": [dict(_bar(D1), v=0, n=0)]}}
    bars = parse_bars(json.dumps(body).encode()).with_columns(
        source=pl.lit("alpaca"), last=pl.col("close")
    )
    with lake.write("bars") as write:
        write.put("daily_bars", bars)
        write.commit()
    _put(lake, f"bars/{D1}/{D1}/0", body)
    _reference(lake, grouped_request(D1), [{"T": "AAA", "v": 5}])
    key = "daily_bars", str(D1)
    assert _rows(lake)[key]["state"] == "ok"
    with lake.write("changed") as write:
        write.put("daily_bars", bars.with_columns(high=13.0))
        write.commit()
    assert _rows(lake)[key]["state"] == "fail"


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


def _last_sale_review(lake):
    from dataclasses import asdict

    from equitylake_core.files import write_json_atomic

    from usequity.datasets.daily_bars.closes import priced
    from usequity.steps import close_reviews

    body = {"bars": {"AAA": [_bar(D1)]}}
    bars = priced(parse_bars(json.dumps(body).encode())).with_columns(source=pl.lit("alpaca"))
    with lake.write("bars") as write:
        write.put("daily_bars", bars)
        write.commit()
    _put(lake, f"bars/{D1}/{D1}/0", body)
    _reference(lake, grouped_request(D1), [{"T": "AAA", "v": 100, "c": 11}])
    listing = dict(ticker="AAA", market="stocks", locale="us", active=True, primary_exchange="XNAS")
    _reference(lake, listing_request(D1, "AAA"), [listing])
    trade = dict(t=f"{D1}T20:00:00.123456789Z", p=12, s=2, x="Q", c=["@", "M"])
    kept = _put(lake, f"trades/{D1}/{D1}/0", {"trades": {"AAA": [trade]}})
    with sql.views(lake) as found:
        bar = found.frame("SELECT * FROM daily_bars")
    selected = pl.DataFrame(
        {
            "trade_date": [D1],
            "symbol": ["AAA"],
            "price": [12.0],
            "basis": ["official_close"],
            "venue": ["Q"],
            "size": [None],
            "at": [datetime.fromisoformat(trade["t"])],
        }
    )
    review = close_reviews.Review(
        day=str(D1),
        symbol="AAA",
        decision="keep_last_sale",
        snapshot=lake.snapshot(),
        reviewed_at="2026-06-02T13:00:00Z",
        minutes=5,
        odd_lot_at=f"{D1}T19:00:00Z",
        last_sale_at=f"{D1}T19:30:00Z",
        last_sale_size=100,
        last_sale_venue="D",
        observation=close_reviews.observe(bar, selected, False, "XNAS", 11.0, [trade]),
    )
    write_json_atomic(lake.root / close_reviews.FILE, {"format": 1, "reviews": [asdict(review)]})
    return kept, trade, bars, selected


def test_last_sale_is_a_narrow_review_not_a_symbol_exemption(lake):
    from usequity.console import operations

    _, trade, _, _ = _last_sale_review(lake)
    original = lake.snapshot()
    result = verify.verify(lake)
    verify.save(result, lake.root)
    assert lake.snapshot() == original
    verdict = next(c for c in result.checks if c.name == "replay official_closes")
    assert verdict.state == "ok" and "AAA" in verdict.detail
    check = operations._check(lake.root, original)
    (item,) = check["reviews"]
    assert item["state"] == "verified" and item["decision"] == "keep_last_sale"
    assert (item["last"], item["marker"], item["quantity"]) == (11, 12, 2)
    assert "prints" not in item and "observation" not in item
    # Another ticker on the same day and the same ticker on a different day still warn.
    _put(lake, f"trades/{D1}/{D1}/1", {"trades": {"BBB": [dict(trade, c=["6"])]}}, "BBB")
    _put(lake, f"bars/{D2}/{D2}/0", _publish(lake, D2, ["AAA"]))
    other = dict(trade, t=f"{D2}T20:00:00Z", c=["6"])
    _put(lake, f"trades/{D2}/{D2}/0", {"trades": {"AAA": [other]}})
    rows = _rows(lake)
    for day in (D1, D2):
        row = rows["official_closes", str(day)]
        assert row["state"] == "warn" and "1 answered rows not published" in row["detail"]
    assert rows["official_closes", str(D1)]["reviews"][0]["state"] == "verified"


def test_recheck_after_window_rolls_and_changed_or_missing_tape(lake):
    kept, trade, _, _ = _last_sale_review(lake)
    _put(lake, f"bars/{D2}/{D2}/0", _publish(lake, D2, ["AAA"]))

    def older():
        with sql.views(lake) as found:
            rows = replay.inspect(lake, found, sessions=1)
        return next(r for r in rows if r["dataset"] == "official_closes" and r["date"] == str(D1))

    assert older()["state"] == "ok"
    # Same price, different quantity. Selection discards the quantity on official prints.
    changed = _put(lake, f"trades/{D1}/{D1}/1", {"trades": {"AAA": [dict(trade, s=3)]}})
    row = older()
    assert row["state"] == "warn" and row["reviews"][0]["changed"] == ["prints"]
    (lake.root / kept.payload_path).unlink()
    (lake.root / changed.payload_path).unlink()
    row = older()
    assert row["state"] == "warn" and row["status"] == "missing"
    assert row["reviews"][0]["state"] == "changed"


def test_review_does_not_hide_bar_change_or_published_mismatch(lake):
    _, _, bars, selected = _last_sale_review(lake)
    with lake.write("changed") as write:
        write.put("daily_bars", bars.with_columns(close=10.0, last=10.0))
        write.commit()
    key = "official_closes", str(D1)
    row = _rows(lake)[key]
    assert row["state"] == "warn" and row["reviews"][0]["changed"] == ["daily"]
    with lake.write("published") as write:
        write.put("daily_bars", bars)
        write.put("official_closes", selected.with_columns(source=pl.lit("alpaca"), price=13.0))
        write.commit()
    row = _rows(lake)[key]
    assert row["state"] == "fail" and "published" in row["reviews"][0]["changed"]


def test_invalid_or_duplicate_reviews_do_not_clear_a_warning(lake):
    from usequity.steps import close_reviews

    _last_sale_review(lake)
    path = lake.root / close_reviews.FILE
    body = json.loads(path.read_text())
    body["reviews"] *= 2
    path.write_text(json.dumps(body))
    row = _rows(lake)["official_closes", str(D1)]
    assert row["state"] == "warn" and "reviews" not in row
    path.write_text("{")
    assert any("invalid last-sale review file" in d for _, _, d in replay.replay(lake))
