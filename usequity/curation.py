from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta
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
    availability_policy=None,
):
    """Convert an explicit source schedule to UTC. Supply closed dates as separate rows.

    This does not guess holidays from weekdays and does not generate publication evidence.
    Published_at may only be supplied when the retained evidence establishes it.

    availability_policy="session_outcome_v1" instead bounds each row's market visibility
    by its own outcome: an open session is certain at its close and a closed date at the
    start of that local date. A closed item marked "closure_known": "day_end" is only
    certain at the end of that date; use it for unscheduled closures whose announcement
    before the date is not evidenced.
    """
    if availability_policy not in (None, "session_outcome_v1") or (
        availability_policy and published_at
    ):
        raise LakeError("INVALID_REQUEST", "Choose one explicit calendar availability rule")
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
        known = item.get("closure_known", "day_start")
        if known not in {"day_start", "day_end"} or (item["is_open"] and "closure_known" in item):
            raise LakeError("SCHEMA_ERROR", "closure_known applies to closed dates only")
        if availability_policy:
            closed_day = day + timedelta(days=1) if known == "day_end" else day
            bound = (
                row["close_at"]
                if row["is_open"]
                else utc(datetime.combine(closed_day, time()).replace(tzinfo=zone))
            )
            row.update(
                source_published_at=bound,
                market_available_at=bound,
                publication_evidence_id=evidence_id,
                publication_precision="second",
            )
        detail = {k: item[k] for k in ("reason", "closure_known") if item.get(k)}
        if availability_policy:
            detail["availability_policy"] = availability_policy
        if detail:
            row["metadata_json"] = json.dumps(detail, sort_keys=True)
        rows.append(row)
    return {"trading_sessions": rows}
