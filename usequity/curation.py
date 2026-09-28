from __future__ import annotations

from datetime import date, datetime, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .core import utc
from .errors import LakeError


def calendar_from_schedule(
    schedule,
    *,
    calendar_id,
    timezone,
    source_id,
    evidence_id,
    published_at=None,
    publication_precision="unknown",
):
    """Convert an explicit source schedule to UTC. Supply closed dates as separate rows.

    This does not guess holidays from weekdays and does not generate publication evidence.
    Published_at may only be supplied when the retained evidence establishes it.
    """
    try:
        zone = ZoneInfo(timezone)
    except ZoneInfoNotFoundError:
        raise LakeError("INVALID_TIME", "Unrecognized exchange timezone") from None
    rows, dates = [], set()
    for item in schedule:
        day = date.fromisoformat(item["session_date"])
        if day in dates or type(item.get("is_open")) is not bool:
            raise LakeError(
                "SCHEMA_ERROR", "Explicit unique calendar dates and open state required"
            )
        dates.add(day)
        row = {
            "calendar_id": calendar_id,
            "session_date": day,
            "session_scope": "regular",
            "timezone": timezone,
            "is_open": item["is_open"],
            "source_id": source_id,
            "evidence_ids": [evidence_id],
            "quality_flags": [],
        }
        if published_at:
            row.update(
                source_published_at=published_at,
                market_available_at=published_at,
                publication_evidence_id=evidence_id,
                publication_precision=publication_precision,
            )
        for target, source in (("open_at", "open_local"), ("close_at", "close_local")):
            if not item["is_open"]:
                if item.get(source):
                    raise LakeError("SCHEMA_ERROR", "Closed session must not have trading times")
                row[target] = None
                continue
            if not item.get(source):
                raise LakeError("COVERAGE_GAP", "Open session needs explicit local boundaries")
            naive = datetime.combine(day, time.fromisoformat(item[source]))
            if naive.tzinfo is not None:
                raise LakeError("INVALID_TIME", "Schedule time must be local and unzoned")
            local = naive.replace(tzinfo=zone)
            converted = utc(local)
            if (
                local.utcoffset() != local.replace(fold=1).utcoffset()
                or converted.astimezone(zone).replace(tzinfo=None) != naive
            ):
                raise LakeError("INVALID_TIME", "Ambiguous or nonexistent local schedule time")
            row[target] = converted
        if row["is_open"] and row["open_at"] >= row["close_at"]:
            raise LakeError("INVALID_TIME", "Regular session boundaries must be ordered")
        rows.append(row)
    return {"trading_sessions": rows}
