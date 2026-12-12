"""Replay SEC parses from saved EDGAR-shaped documents.

The bodies are written for the test, in the shape the parsers already accept.
EDGAR's own text may be copied; these particular files are not taken from a
lake, so the test does not depend on one.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import polars as pl
from equitylake_core.source import ReplayFetcher, gather

from usequity.datasets.filings.sec import DailyIndex, OlderFilings, Submissions, split_submissions
from usequity.datasets.financial_facts.sec import CompanyFacts
from usequity.datasets.issuers.sec import CompanyTickers

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "sec"
CIK = "0000320193"
GAPS = pl.DataFrame({"period": ["write"], "entity": [""]})


def _body(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def _one(source, key: str, name: str) -> pl.DataFrame:
    gathered = gather(ReplayFetcher({key: [_body(name)]}), source, GAPS)
    assert gathered.failed == []
    return gathered.rows


def test_the_ticker_list_index_submissions_and_facts_replay():
    tickers = _one(CompanyTickers(), "company_tickers_exchange", "company_tickers_exchange.json")
    assert tickers.rows() == [(CIK, "EX", "Nasdaq")]

    day = date(2025, 11, 3)
    index = _one(DailyIndex(day), f"form-index/{day:%Y%m%d}", "form.20251103.idx")
    assert index.rows() == [
        ("10-Q", CIK, "A-Q4"),
        ("SCHEDULE 13G/A", CIK, "A-13G"),
        ("4", "0001234567", "X-4"),
    ]

    # From 2026-12-07 EDGAR publishes the day as JSON and no longer as form.idx.
    day = date(2026, 12, 7)
    assert DailyIndex(day).plan(GAPS)[0].url.endswith("/2026/QTR4/index.20261207.json")
    assert DailyIndex(date(2026, 12, 4)).plan(GAPS)[0].url.endswith("/form.20261204.idx")
    index = _one(DailyIndex(day), f"form-index/{day:%Y%m%d}", "index.20261207.json")
    assert index.rows() == [
        ("10-Q", CIK, "A-Q4"),
        ("SCHEDULE 13G/A", CIK, "A-13G"),
        ("4", "0001234567", "X-4"),
    ]

    submissions = _one(Submissions([CIK]), f"submissions/{CIK}", "submissions.json")
    issuers, filings, older = split_submissions(submissions)
    assert issuers[0]["name"] == "Example Inc." and issuers[0]["tickers"] == ["EX"]
    assert filings["accession"].to_list() == ["A-K"]
    assert filings["accepted_at"].to_list() == [datetime(2025, 10, 31, 13, 5, 15, tzinfo=UTC)]
    assert older == ["CIK0000320193-submissions-001.json"]

    pages = _one(OlderFilings(older), f"submissions/{older[0]}", "older-filings.json")
    assert pages.select("cik", "accession", "filed").rows() == [(CIK, "A-OLD", date(2010, 10, 27))]

    facts = _one(CompanyFacts([CIK]), f"companyfacts/{CIK}", "companyfacts.json")
    assert facts.select("cik", "concept", "value", "filed").rows() == [
        (CIK, "Revenues", 100.0, date(2025, 1, 31))
    ]
