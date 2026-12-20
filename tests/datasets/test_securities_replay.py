"""Replay the security build from shape-faithful fixtures.

Measured in the raw archive on 2026-12-02, keys and types only. A Massive
ticker page is ``results`` plus ``status``, ``request_id``, ``count`` and,
when another page follows, ``next_url``. A row always has ``ticker``,
``name``, ``active``, ``market``, ``locale``, ``currency_name`` and
``last_updated_utc``; ``type``, ``primary_exchange``, ``cik``, the two FIGIs
and ``delisted_utc`` are absent on some rows. An Alpaca name-change page is
``corporate_actions.name_changes`` plus ``next_page_token``; a row has the two
symbols, ``process_date``, ``id`` and the two cusips. An OpenFIGI mapping
answer is a list, one element per lookup: ``data`` (a candidate has ``name``,
``shareClassFIGI``, ``compositeFIGI``, ``figi``, ``ticker``, ``exchCode``,
``marketSector``, ``securityType``, ``securityType2``, ``securityDescription``)
or a ``warning``. The numbers here are invented. OpenFIGI's descriptions are
not ours to pass on, so none of these names are copied from an answer.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import polars as pl
from equitylake_core.source import ReplayFetcher, gather

from usequity.datasets.securities import Ticker, ids
from usequity.datasets.securities.source import FIRST_NAME_CHANGE, fetch, fill_figis
from usequity.datasets.securities.vendors.alpaca import NameChanges
from usequity.datasets.securities.vendors.massive import tickers_request
from usequity.datasets.securities.vendors.openfigi import FigiLookup

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
TODAY = date(2026, 11, 15)


def _body(vendor: str, name: str) -> bytes:
    return (FIXTURES / vendor / name).read_bytes()


def test_a_build_replays_the_reference_list_and_joins_one_share_class():
    active = tickers_request(True)
    inactive = tickers_request(False)
    replay = ReplayFetcher(
        {
            active.key: [_body("massive", "tickers_active.json")],
            f"{active.key}#2": [_body("massive", "tickers_active_2.json")],
            inactive.key: [_body("massive", "tickers_inactive.json")],
        }
    )
    securities, history, aliases = fetch(
        replay,
        TODAY,
        pl.DataFrame(),
        renames=False,
        figis=False,
    )
    # No FIGI: a hash of the first ticker and its start, which no source dates here.
    zzz = ids.mint("ZZZ", "unknown")
    assert sorted(securities["security_id"].to_list()) == ["BBG001S5N8V8", zzz]
    assert {row["symbol"]: row["security_id"] for row in history.iter_rows(named=True)} == {
        "HDI": "BBG001S5N8V8",
        "HOG": "BBG001S5N8V8",
        "ZZZ": zzz,
    }
    assert aliases.is_empty()
    hog = history.filter(pl.col("symbol") == "HOG")
    assert hog["start_date"].to_list() == [date(2020, 1, 2)]
    assert replay.requests == {"massive": 3}


def test_a_saved_name_change_page_is_one_rename():
    gaps = pl.DataFrame({"period": ["write"], "entity": [""]})
    source = NameChanges(FIRST_NAME_CHANGE, TODAY)
    (planned,) = source.plan(gaps)
    gathered = gather(
        ReplayFetcher({planned.key: [_body("alpaca", "name_changes_page.json")]}),
        source,
        gaps,
    )
    assert gathered.failed == []
    assert gathered.rows.select("old_symbol", "new_symbol", "process_date").rows() == [
        ("HDI", "HOG", "2020-01-01")
    ]


def test_a_saved_mapping_fills_the_figi_and_keeps_a_warning_as_no_match():
    tickers = [
        Ticker("ENT", "Global Eagle Entertainment Inc.", active=False),
        Ticker("NEWS", "NewStar Financial, Inc.", active=False),
    ]
    gaps = pl.DataFrame({"period": ["", ""], "entity": ["ENT", "NEWS"]})
    (planned,) = FigiLookup(keyed=False).plan(gaps)
    replay = ReplayFetcher({planned.key: [_body("openfigi", "mapping.json")]})
    filled, notes = fill_figis(replay, tickers)
    assert [(item.symbol, item.share_class_figi, item.figi_source) for item in filled] == [
        ("ENT", "BBG9", "openfigi"),
        ("NEWS", None, "openfigi"),
    ]
    assert notes == ["openfigi: a FIGI for 1 of 2 tickers without one"]
