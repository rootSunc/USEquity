"""OpenFIGI lookups: batches, the name check, and filling the FIGIs a reference list leaves out."""

from __future__ import annotations

import json

import polars as pl
from equitylake_core.source import Fetcher, Policy, Response

from usequity.datasets.securities import Ticker
from usequity.datasets.securities.source import fill_figis
from usequity.datasets.securities.vendors import openfigi


def test_lookups_are_batched_by_whether_there_is_a_key():
    symbols = [f"S{n}" for n in range(25)] + ["BRK.B"]
    assert len(openfigi.mapping_requests(symbols, keyed=False)) == 3
    (keyed,) = openfigi.mapping_requests(symbols, keyed=True)
    jobs = json.loads(keyed.body)
    assert jobs[-1]["idValue"] == "BRK/B" and jobs[-1]["includeUnlistedEquities"]


def test_a_candidate_must_be_named_like_the_security():
    assert openfigi.same_name(
        "Invesco Emerging Markets Debt Value ETF", "INVESCO EMRG MRKTS DEBT VAL"
    )
    assert not openfigi.same_name("Global Eagle Entertainment Inc.", "ENTRATA INC")
    assert openfigi.same_name("E S B FINL CORP", "E S B FINL CORP")
    candidates = [
        {"name": "ENTRATA INC", "shareClassFIGI": "BBG1", "compositeFIGI": "C1"},
        {"name": "GLOBAL EAGLE ENTERTAINMENT", "shareClassFIGI": "BBG2", "compositeFIGI": "C2"},
    ]
    assert openfigi.choose("Global Eagle Entertainment Inc.", candidates) == ("BBG2", "C2")
    assert openfigi.choose("Global Eagle Entertainment Inc.", candidates[:1]) is None
    twice = [*candidates, {"name": "GLOBAL EAGLE ENT", "shareClassFIGI": "BBG3"}]
    assert openfigi.choose("Global Eagle Entertainment Inc.", twice) is None


def test_missing_figis_are_filled_and_earlier_answers_reused():
    asked = []

    def transport(url, headers, timeout, body=None):
        jobs = json.loads(body)
        asked.extend(job["idValue"] for job in jobs)
        answers = {
            "ENT": [
                {"name": "GLOBAL EAGLE ENTMT", "shareClassFIGI": "BBG9", "compositeFIGI": "C9"}
            ],
            "NEWS": [{"name": "FIRST EAGLE PRIVATE CREDIT", "shareClassFIGI": "BBG8"}],
        }
        return Response(
            200, json.dumps([{"data": answers.get(j["idValue"], [])} for j in jobs]).encode()
        )

    fetcher = Fetcher({"openfigi": Policy("openfigi")}, transport=transport, sleep=lambda _s: None)
    previous = pl.DataFrame(
        {
            "symbol": ["OLD"],
            "name": ["Old Co"],
            "share_class_figi": ["BBG7"],
            "figi": ["C7"],
            "figi_source": ["openfigi"],
        }
    )
    tickers = [
        Ticker("ENT", "Global Eagle Entertainment Inc.", active=False),
        Ticker("NEWS", "NewStar Financial, Inc.", active=False),
        Ticker("OLD", "Old Co", active=False),
        Ticker("ABRpD", "A preferred share"),
        Ticker("AAPL", "Apple", share_class_figi="BBG001S5N8V8", figi_source="massive"),
    ]
    filled, notes = fill_figis(fetcher, tickers, previous)
    assert asked == ["ENT", "NEWS"]
    assert [(t.symbol, t.share_class_figi, t.figi_source) for t in filled] == [
        ("ENT", "BBG9", "openfigi"),
        ("NEWS", None, "openfigi"),
        ("OLD", "BBG7", "openfigi"),
        ("ABRpD", None, None),
        ("AAPL", "BBG001S5N8V8", "massive"),
    ]
    assert notes == ["openfigi: a FIGI for 1 of 2 tickers without one"]


def test_a_ticker_openfigi_had_no_figi_for_is_asked_again_only_while_listed():
    asked = []

    def transport(url, headers, timeout, body=None):
        jobs = json.loads(body)
        asked.extend(job["idValue"] for job in jobs)
        return Response(200, json.dumps([{"data": []} for _ in jobs]).encode())

    fetcher = Fetcher({"openfigi": Policy("openfigi")}, transport=transport, sleep=lambda _s: None)
    previous = pl.DataFrame(
        {
            "symbol": ["GONE", "LIVE"],
            "name": ["Gone Co", "Live Co"],
            "share_class_figi": [None, None],
            "figi": [None, None],
            "figi_source": ["openfigi", "openfigi"],
        },
        schema_overrides={"share_class_figi": pl.String, "figi": pl.String},
    )
    tickers = [Ticker("GONE", "Gone Co", active=False), Ticker("LIVE", "Live Co")]
    filled, _ = fill_figis(fetcher, tickers, previous)
    assert asked == ["LIVE"]
    assert [(t.symbol, t.share_class_figi, t.figi_source) for t in filled] == [
        ("GONE", None, "openfigi"),
        ("LIVE", None, "openfigi"),
    ]
