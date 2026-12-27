"""Closing venue evidence must be tied to the historical session or class."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime

import polars as pl
from equitylake_core.raw import RawArchive

from usequity.datasets.securities.vendors.massive import (
    listing_request,
    listings_request,
    tickers_request,
)
from usequity.sources.massive import next_page
from usequity.steps.listings import replay_listing

DAY = date(2026, 6, 2)
BEFORE = date(2026, 6, 1)
AFTER = date(2026, 6, 3)


def _row(symbol="AAA", exchange="ARCX", **fields):
    return {
        "ticker": symbol,
        "active": True,
        "market": "stocks",
        "locale": "us",
        "primary_exchange": exchange,
        "share_class_figi": "class-" + symbol,
        "composite_figi": "figi-" + symbol,
        **fields,
    }


def _save(archive, request, rows, captured=AFTER, **extra):
    body = json.dumps(dict(status="OK", count=len(rows), results=rows, **extra)).encode()
    archive.put(
        request.source,
        request.key,
        request.url,
        dict(request.params),
        200,
        body,
        fetched_at=datetime.combine(captured, datetime.min.time(), UTC),
    )
    return body


def _venues(archive, *, end=None):
    history = pl.DataFrame(
        {
            "symbol": ["AAA"],
            "security_id": ["class-AAA"],
            "start_date": [BEFORE],
            "end_date": [end],
        },
        schema_overrides={"end_date": pl.Date},
    )
    known = pl.DataFrame({"security_id": ["class-AAA"], "exchange": ["XNAS"]})
    return replay_listing(archive, history, known, DAY)


def test_dated_listing_overrides_current_exchange_without_consulting_prices(tmp_path):
    archive = RawArchive(tmp_path)
    _save(archive, listing_request(AFTER, "AAA"), [_row(exchange="XNYS")])
    assert _venues(archive)["AAA"] == "XNAS"
    _save(archive, listing_request(DAY, "AAA"), [_row()])
    assert _venues(archive)["AAA"] == "ARCX"
    _save(archive, listings_request(DAY), [_row(exchange="XNYS")])
    assert _venues(archive)["AAA"] is None


def test_directory_requires_the_whole_dated_page_chain(tmp_path):
    archive = RawArchive(tmp_path)
    first = listings_request(DAY)
    body = _save(archive, first, [_row()], next_url=first.url + "?cursor=next")
    assert _venues(archive)["AAA"] == "XNAS"
    following = next_page(first, body)
    assert following is not None
    _save(archive, following, [_row("BBB", "BATS")])
    assert _venues(archive) == {"AAA": "ARCX", "BBB": "BATS"}


def test_missing_exchange_requires_same_identity_and_an_earlier_observation(tmp_path):
    archive = RawArchive(tmp_path)
    _save(archive, tickers_request(True), [_row(), _row("BBB"), _row("CCC")], BEFORE)
    _save(archive, tickers_request(True), [_row(exchange="XNYS")], AFTER)
    assert _venues(archive)["AAA"] == "ARCX"
    _save(
        archive,
        listings_request(DAY),
        [
            _row(exchange=None),
            _row("BBB", None, share_class_figi="another-class"),
            _row("CCC", None, composite_figi="another-figi"),
            _row("DDD", None),
        ],
    )
    assert _venues(archive) == {"AAA": "ARCX", "BBB": None, "CCC": None, "DDD": None}


def test_inactive_listing_requires_matching_class_and_last_session(tmp_path):
    archive = RawArchive(tmp_path)
    request = listing_request(DAY, "AAA", active=False)
    inactive = _row(active=False, delisted_utc=f"{DAY}T00:00:00Z")
    _save(archive, request, [dict(inactive, share_class_figi="reused")])
    _save(archive, request, [dict(inactive, delisted_utc=f"{BEFORE}T00:00:00Z")])
    assert _venues(archive, end=DAY)["AAA"] == "XNAS"
    _save(archive, request, [inactive])
    assert _venues(archive, end=AFTER)["AAA"] == "XNAS"
    assert _venues(archive, end=DAY)["AAA"] == "ARCX"
