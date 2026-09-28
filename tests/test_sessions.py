import pytest

from usequity import LakeError
from usequity.curation import calendar_from_schedule


def test_new_york_open_and_duplicate_day():
    day = {
        "session_date": "2025-01-08",
        "is_open": True,
        "open_local": "09:30",
        "close_local": "16:00",
    }
    args = dict(
        calendar_id="XNYS", timezone="America/New_York", source_id="fixture", evidence_id="test"
    )
    rows = calendar_from_schedule([day], **args)["trading_sessions"]
    assert rows[0]["open_at"].isoformat() == "2025-01-08T14:30:00+00:00"
    with pytest.raises(LakeError):
        calendar_from_schedule([day, day], **args)


def test_calendar_session_outcome_policy():
    import json

    rows = calendar_from_schedule(
        [
            {
                "session_date": "2025-01-08",
                "is_open": True,
                "open_local": "09:30",
                "close_local": "16:00",
            },
            {"session_date": "2025-01-09", "is_open": False, "reason": "National Day of Mourning"},
        ],
        calendar_id="XNYS",
        timezone="America/New_York",
        source_id="review",
        evidence_id="e1",
        availability_policy="session_outcome_v1",
    )["trading_sessions"]
    assert rows[0]["market_available_at"] == rows[0]["close_at"]
    assert rows[1]["market_available_at"].isoformat() == "2025-01-09T05:00:00+00:00"
    assert json.loads(rows[1]["metadata_json"])["reason"] == "National Day of Mourning"
    late = calendar_from_schedule(
        [{"session_date": "2025-01-09", "is_open": False, "closure_known": "day_end"}],
        calendar_id="XNYS",
        timezone="America/New_York",
        source_id="review",
        evidence_id="e1",
        availability_policy="session_outcome_v1",
    )["trading_sessions"][0]
    assert late["market_available_at"].isoformat() == "2025-01-10T05:00:00+00:00"
    assert all(r["publication_precision"] == "second" for r in rows)
    with pytest.raises(LakeError):
        calendar_from_schedule(
            [],
            calendar_id="X",
            timezone="America/New_York",
            source_id="s",
            evidence_id="e",
            published_at="2024-01-01T00:00:00Z",
            availability_policy="session_outcome_v1",
        )
