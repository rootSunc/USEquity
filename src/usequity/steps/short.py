"""Bring ``short_volume`` and ``short_interest`` up to date from FINRA.

Short volume: each session from 2016-01-04 to the last finished one that the
lake has not answered, a slice of days a snapshot. A day counts as answered
when its consolidated file was read or, before 2018-08, the files of the
facilities that reported every day; a facility with no file that day (403)
reported nothing. A session still without its file two weeks on is taken to
have none, and is reported.

Short interest: each settlement date FINRA lists that the lake has not read,
and the latest few again, since FINRA revises a figure within weeks.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta

import polars as pl
from equitylake_core.coverage import attempted, label
from equitylake_core.lake import Lake
from equitylake_core.lock import lake_lock
from equitylake_core.source import Fetcher, gather

from usequity.datasets.short_interest import finra as interest
from usequity.datasets.short_volume import finra as volume
from usequity.health import Report, final_session, lost_periods
from usequity.sources.finra import NAME

VOLUME = "short_volume"
INTEREST = "short_interest"
#: The first session short volume is kept for: where the lake's bars begin.
FIRST_DAY = date(2016, 1, 4)
#: Sessions written per snapshot.
CHUNK = 60
#: How long after a session its file may still come; after that it is taken to have none.
GIVE_UP = timedelta(days=14)
#: Settlement dates read again each run, newest first, for FINRA's revisions.
REREAD = 2
#: Sessions after a settlement date by which FINRA has surely posted it.
POSTED_WITHIN = 10


def _done(lake: Lake, dataset: str) -> set[str]:
    with lake.catalog() as catalog:
        checks = attempted(catalog, dataset)
    return set(checks.filter(pl.col("outcome") == "complete")["period"].to_list())


def _sessions(lake: Lake) -> list[date]:
    return sorted(Lake.load(lake, "trading_calendar", columns=["trade_date"])["trade_date"])


def refresh_volume(
    lake: Lake,
    fetcher: Fetcher,
    report: Report,
    now: datetime,
    *,
    limit: int | None = None,
    progress: Callable[[str], None] = lambda _line: None,
) -> None:
    """Read the sessions the lake has not answered, oldest first, up to *limit* of them."""
    last = final_session(lake, now)
    if last is None:
        return
    read = _done(lake, VOLUME) | lost_periods(lake, VOLUME)
    owed = [
        day for day in _sessions(lake) if FIRST_DAY <= day <= last and day.isoformat() not in read
    ]
    taken = owed if limit is None else owed[:limit]
    missing: list[str] = []
    absent_days: list[str] = []
    for start in range(0, len(taken), CHUNK):
        days = taken[start : start + CHUNK]
        gathered = gather(fetcher, volume.Days(days), pl.DataFrame())
        # A facility's 403 is a day it had no file for; any other failure leaves the day owed.
        absent = {failure.request.cells[0] for failure in gathered.failed if failure.status == 403}
        failed = {failure.request.cells[0] for failure in gathered.failed if failure.status != 403}
        if failed:
            first = next(f for f in gathered.failed if f.status != 403)
            report.notes.append(f"short volume: {len(failed)} failed file(s), first: {first}")
        rows = gathered.rows
        if not rows.height and gathered.failed and not gathered.empty:
            # Every file of the batch refused: FINRA is not answering, not out of files.
            report.failures.append(
                f"short volume: FINRA answered no file from {days[0]} on ({gathered.failed[0]})"
            )
            return
        served = set(rows["trade_date"]) if rows.height else set()
        answered, frames = [], []
        for day in days:
            label = day.isoformat()
            wanted = volume.files(day)
            if any((label, file) in failed for file in wanted):
                missing.append(label)
                continue
            required = ("CNMS",) if wanted == ("CNMS",) else volume.REQUIRED
            if any((label, file) in absent for file in required):
                # A day is taken to have no file only when long past and FINRA served
                # files of other days in the same batch: a refused batch is not an answer.
                if last - day <= GIVE_UP or not served or day in served:
                    missing.append(label)
                    continue
                # Long past and still no file: FINRA has none for that session.
                absent_days.append(label)
                answered.append(label)
                continue
            if day not in served:
                # A valid zero count in one facility cannot settle a session
                # with no data from any facility.
                missing.append(label)
                continue
            part = rows.filter(pl.col("trade_date") == day)
            answered.append(label)
            origin = "consolidated" if wanted == ("CNMS",) else "facilities"
            combined = (
                part.drop("file")
                if origin == "consolidated"
                else volume.combine([part.drop("file")])
            )
            frames.append(combined.with_columns(origin=pl.lit(origin), source=pl.lit(NAME)))
        if not answered:
            continue
        found = pl.concat(frames) if frames else pl.DataFrame()
        with lake_lock(lake.root), lake.write(f"short-volume-{answered[0]}") as write:
            if found.height and write.put(VOLUME, found) != found.height:
                raise ValueError(f"short volume: rejected rows in {answered[0]}..{answered[-1]}")
            write.complete(VOLUME, answered)
            commit = write.commit(message=f"short volume {answered[0]}..{answered[-1]}")
        if commit is not None:
            report.commits.append(commit)
        progress(f"short volume {answered[0]}..{answered[-1]}: {found.height:,} rows")
    if taken:
        read_now = len(taken) - len(missing) - len(absent_days)
        report.notes.append(f"short volume: {read_now} session(s) read")
    if absent_days:
        report.notes.append(
            f"short volume: FINRA has no file for {len(absent_days)} session(s), "
            f"from {absent_days[0]}"
        )
    if missing:
        report.missing.extend(date.fromisoformat(label) for label in missing)
        report.notes.append(
            f"short volume: no file yet for {len(missing)} session(s), from {missing[0]}"
        )


def published(settled: date, sessions: list[date]) -> date:
    """The :data:`POSTED_WITHIN`-th session after *settled*: a day FINRA has posted it by."""
    later = [day for day in sessions if day > settled]
    if len(later) >= POSTED_WITHIN:
        return later[POSTED_WITHIN - 1]
    return settled + timedelta(days=2 * POSTED_WITHIN)


def refresh_interest(
    lake: Lake,
    fetcher: Fetcher,
    report: Report,
    *,
    progress: Callable[[str], None] = lambda _line: None,
) -> None:
    """Read the settlement dates FINRA lists that the lake has not, and the latest again."""
    listing = gather(fetcher, interest.Partitions(), pl.DataFrame())
    if listing.failed:
        report.failures.append(f"short interest: no settlement dates ({listing.failed[0]})")
        return
    listed = listing.rows["settlement_date"].to_list() if listing.rows.height else []
    read = _done(lake, INTEREST)
    excluded = lost_periods(lake, INTEREST)
    eligible = [day for day in listed if label("month", day) not in excluded]
    owed = [day for day in eligible if day.isoformat() not in read]
    again = [day for day in listed[-REREAD:] if day in eligible and day not in owed]
    sessions = _sessions(lake)
    unread = []
    for day in owed + again:
        gathered = gather(fetcher, interest.SettlementDates([day]), pl.DataFrame())
        if gathered.failed:
            unread.append(day)
            continue
        rows = gathered.rows
        found = (
            rows.unique(
                ["symbol", "settlement_date"], keep="last", maintain_order=True
            ).with_columns(published=pl.lit(published(day, sessions)), source=pl.lit(NAME))
            if rows.height
            else rows
        )
        with lake_lock(lake.root), lake.write(f"short-interest-{day}") as write:
            if found.height:
                write.put(INTEREST, found)
            write.complete(INTEREST, [day.isoformat()])
            commit = write.commit(message=f"short interest {day}")
        if commit is not None:
            report.commits.append(commit)
        progress(f"short interest {day}: {found.height:,} rows")
    if owed:
        report.notes.append(
            f"short interest: {len([day for day in owed if day not in unread])} settlement "
            "date(s) read"
        )
    if unread:
        report.failures.append(
            f"short interest: {len(unread)} settlement date(s) not read, from {unread[0]}"
        )
