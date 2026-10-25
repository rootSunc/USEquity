import json
from datetime import UTC, date, datetime

from usequity.session_bars import aggregate_pages


def bar(minute=30, **changes):
    return {
        "t": f"2024-01-02T14:{minute:02}:00Z",
        "o": 10,
        "h": 12,
        "l": 9,
        "c": 11,
        "v": 0.1,
        "n": 1,
        **changes,
    }


def page(bars, token=None):
    return {
        "evidence_id": "synthetic-response",
        "observed_at": "2026-10-25T12:00:00Z",
        "body": json.dumps({"bars": {"ABC": bars}, "next_page_token": token}).encode(),
    }


def test_regular_minutes():
    session = {
        "session_date": date(2024, 1, 2),
        "open_at": datetime(2024, 1, 2, 14, 30, tzinfo=UTC),
        "close_at": datetime(2024, 1, 2, 14, 32, tzinfo=UTC),
        "evidence_ids": ["c"],
        "fact_version_id": "f",
    }
    p = {"symbols": "ABC", "calendar_id": "XNYS", "gap_policy": "report", "feed": "iex"}
    rows, summary = aggregate_pages([page([bar(), bar(31)])], p, session, {"source": "test"})
    assert rows[0]["source_trade_count"] == 2
    assert summary["expected_minutes_per_symbol"] == 2
