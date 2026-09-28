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
