"""Bring ``insider_transactions``, ``insider_owners`` and ``insider_footnotes`` up to date.

Each quarter SEC lists that the lake has not read is downloaded into the
staging directory, read and deleted, and written with the quarter marked
complete, one snapshot per quarter, so a stopped backfill resumes at the next
one. A quarter already marked complete is read again when its footnotes are
missing. Then each ownership filing in ``filings`` since the last read quarter
that the lake does not hold yet is read from its own XML, a slice per run.
When SEC publishes that quarter, the filings already read from their XML
are kept: the XML holds amounts exactly where the data set rounds them to
two decimals, and the two do not always list a filing's lines in the same
order, so each filing's lines come from one of them only.

Ownership XML was mandatory from 2003-06-30; SEC's quarterly data sets start
in 2006. Filings of 2003-06-30 to 2005-12-31 are read from XML after the
newer filings of the run, so a catch-up of recent filings is not starved.
The two backlogs (early XML and missing footnotes) have independent limits.
Provider errors there are retryable, while errors in the current feed still
fail the update. A successful response is retired by the coverage ledger or
the stored rows, never by the local retry file.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import polars as pl
from equitylake_core.coverage import attempted
from equitylake_core.lake import Lake
from equitylake_core.lock import lake_lock
from equitylake_core.source import Fetcher, FetchError, gather

from usequity.datasets.insider_transactions import sec as form345
from usequity.health import Report, completed_files, lost_periods
from usequity.sources import sec

DATASET = "insider_transactions"
OWNERS = "insider_owners"
FOOTNOTES = "insider_footnotes"
#: Ownership XML became mandatory on this day; earlier paper filings are not read.
XML_FROM = date(2003, 6, 30)
#: Filings read from their XML in one run: SEC takes about 600 ownership filings
#: a day, so a run keeps up, and the first catches up on a quarter in a few.
PER_RUN = 5000
HISTORY_LIMIT = 500
FOOTNOTE_LIMIT = 100
RETRY_FILE = Path("logs") / "insider-retries.json"
#: Filings written per snapshot, so a stopped run keeps what it read.
CHUNK = 1000
_FILING_COLUMNS = ["cik", "accession", "form", "filed", "primary_document"]


def done(lake: Lake) -> set[str]:
    """The quarters already read."""
    return completed_files(lake, DATASET)


def after(quarter: str) -> date:
    """The first day after *quarter* (``2026q3`` -> 2026-10-01)."""
    year, number = (int(part) for part in quarter.split("q"))
    return date(year + 1, 1, 1) if number == 4 else date(year, 3 * number + 1, 1)


def _names(lake: Lake) -> set[str]:
    return {item.dataset for item in lake.summary()}


def _footnote_quarters(lake: Lake) -> set[str]:
    """Quarters whose footnotes have been read, including a quarter with none."""
    with lake.catalog() as catalog:
        checks = attempted(catalog, FOOTNOTES)
    if checks.is_empty():
        return set()
    return set(checks.filter(pl.col("outcome") == "complete")["period"].to_list())


def refresh(
    lake: Lake,
    fetcher: Fetcher,
    report: Report,
    *,
    limit: int | None = PER_RUN,
    download: Callable[..., int] | None = None,
    progress: Callable[[str], None] = lambda _line: None,
) -> None:
    """Read the quarters SEC lists that the lake has not, then up to *limit* newer filings."""
    listing = gather(
        fetcher, form345.Listing(), pl.DataFrame({"period": ["write"], "entity": [""]})
    )
    if listing.failed:
        report.failures.append(f"insider transactions: no quarter listing ({listing.failed[0]})")
        return
    listed = dict(listing.rows.iter_rows()) if "quarter" in listing.rows.columns else {}
    read = done(lake)
    noted = _footnote_quarters(lake)
    excluded = lost_periods(lake, DATASET, OWNERS)
    owed = [quarter for quarter in listed if quarter not in read or quarter not in noted]
    deferred = [q for q in owed if q.upper() in excluded]
    if deferred:
        report.notes.append(f"insider: deferred shared packages (lost {deferred})")
        owed = [q for q in owed if q not in deferred]
    if owed and not _read_quarters(lake, fetcher, report, owed, listed, download, progress):
        return
    read |= set(owed)
    if not read:
        return
    owed_now = pending(lake, after(max(read)))
    errors = _batch(lake, fetcher, report, "current", owed_now, limit, progress)
    if errors:
        report.failures.append(
            f"insider transactions: {len(errors)} filing(s) not read ({errors[0]})"
        )


def refresh_history(
    lake: Lake,
    fetcher: Fetcher,
    report: Report,
    now: datetime,
    *,
    limit: int = HISTORY_LIMIT,
    footnote_limit: int = FOOTNOTE_LIMIT,
    progress: Callable[[str], None] = lambda _line: None,
) -> None:
    """Bound historical work independently of the current XML queue."""
    retry = lake.root / RETRY_FILE
    state = json.loads(retry.read_text(encoding="utf-8")) if retry.exists() else {}
    for queue, budget in (("history", limit), ("footnotes", footnote_limit)):
        if budget <= 0:
            continue
        owed = (
            pending(lake, XML_FROM, date(2005, 12, 31))
            if queue == "history"
            else pending_footnotes(lake)
        )
        saved = dict(state.get(queue, {}))  # edited below, then compared with the stored one
        if saved:
            # Drop obsolete retries after a restored snapshot or an intervening import.
            remaining = set(owed["accession"].to_list()) if owed.height else set()
            saved = {k: v for k, v in saved.items() if k in remaining}
        blocked = [k for k, v in saved.items() if datetime.fromisoformat(v["next"]) > now]
        ready = owed.filter(~pl.col("accession").is_in(blocked)) if blocked else owed
        # Reserve a quarter for the oldest eligible retries. Either side
        # can use the other's spare budget.
        if saved and ready.height:
            waiting = ready.filter(pl.col("accession").is_in(list(saved))).sort(
                pl.col("accession").replace_strict({k: v["next"] for k, v in saved.items()})
            )
            fresh = ready.filter(~pl.col("accession").is_in(list(saved)))
            reserved = max(1, budget // 4)
            ready = pl.concat([waiting.head(reserved), fresh.head(budget), waiting.slice(reserved)])
        chunk = ready.head(budget)
        failures = _batch(
            lake,
            fetcher,
            report,
            queue,
            chunk,
            budget,
            progress,
            backlog=owed.height,
            deferred=len(blocked),
        )
        previous = saved.copy()
        if chunk.height:
            for accession in chunk["accession"]:
                saved.pop(accession, None)
        for error in failures:
            accession = error.request.cells[0][1]
            attempts = previous.get(accession, {}).get("attempts", 0) + 1
            delay = timedelta(hours=min(168, 12 * 2 ** min(attempts - 1, 4)))
            saved[accession] = {
                "attempts": attempts,
                "status": error.status,
                "last": now.isoformat(),
                "next": (now + delay).isoformat(),
            }
        if state.get(queue, {}) != saved:
            state[queue] = saved
            retry.parent.mkdir(exist_ok=True)
            with TemporaryDirectory(dir=retry.parent) as temp:
                staged = Path(temp) / retry.name
                staged.write_text(json.dumps(state, sort_keys=True), encoding="utf-8")
                staged.replace(retry)
        if saved:
            report.notes.append(f"insider {queue}: {len(saved)} retries tracked in {RETRY_FILE}")


def _read_quarters(lake, fetcher, report, owed, urls, download, progress) -> bool:
    download = download or sec.download
    policy = fetcher.policies[sec.NAME]
    parent = lake.root / "staging"
    parent.mkdir(exist_ok=True)
    for quarter in owed:
        with TemporaryDirectory(prefix="form345-", dir=parent) as temp:
            target = Path(temp) / f"{quarter}_form345.zip"
            try:
                size = download(policy, urls[quarter], target)
            except OSError as exc:
                report.failures.append(f"insider transactions: {quarter} not downloaded ({exc})")
                return False
            lines, owners, footnotes = form345.extract(target, quarter)
        held = _read_from_filings(lake, quarter)
        if held.height:
            lines = lines.join(held, on="accession", how="anti")
            owners = owners.join(held, on="accession", how="anti")
            footnotes = footnotes.join(held, on="accession", how="anti")
        with lake_lock(lake.root), lake.write(f"insider-{quarter}") as write:
            if lines.height:
                write.put(DATASET, lines)
            if owners.height:
                write.put(OWNERS, owners)
            if footnotes.height:
                write.put(FOOTNOTES, footnotes)
            write.complete(DATASET, [quarter])
            write.complete(FOOTNOTES, [quarter])
            commit = write.commit(message=f"insider transactions {quarter}")
        if commit is not None:
            report.commits.append(commit)
        progress(
            f"insider transactions {quarter}: {size / 1e6:,.0f} MB, "
            f"{lines.height:,} lines, {owners.height:,} owners, {footnotes.height:,} footnotes"
        )
    report.notes.append(f"insider transactions: {len(owed)} quarter(s) read")
    return True


def _read_from_filings(lake: Lake, quarter: str) -> pl.DataFrame:
    """The accessions of *quarter* the lake read from the filing's own XML."""
    if OWNERS not in _names(lake):
        return pl.DataFrame(schema={"accession": pl.String})
    year, number = (int(part) for part in quarter.split("q"))
    start = date(year, 3 * number - 2, 1)
    return (
        lake.load(OWNERS, start=start, columns=["accession", "filed", "package"])
        .filter(pl.col("package").is_null() & (pl.col("filed") < after(quarter)))
        .select("accession")
        .unique()
    )


def _eligible(lake: Lake, filings: pl.DataFrame) -> pl.DataFrame:
    excluded = lost_periods(lake, DATASET, OWNERS)
    if not excluded or filings.is_empty():
        return filings
    filed = pl.col("filed").dt
    quarter = pl.format("{}Q{}", filed.year(), filed.quarter())
    return filings.filter(~quarter.is_in(sorted(excluded)))


def pending(lake: Lake, since: date, until: date | None = None) -> pl.DataFrame:
    """Ownership filings in *since*..*until* that the lake has neither rows nor an answer for."""
    names = _names(lake)
    if "filings" not in names:
        return pl.DataFrame()
    filings = (
        lake.load(
            "filings",
            start=since,
            end=until,
            columns=_FILING_COLUMNS,
            where=pl.col("form").is_in(form345.FORMS),
        )
        .filter(pl.col("primary_document").str.ends_with(".xml"))
        .sort("filed", "accession")
        .unique("accession", keep="first", maintain_order=True)
    )
    for name in (DATASET, OWNERS):
        if name in names:
            held = lake.load(name, start=since, end=until, columns=["accession"]).unique()
            filings = filings.join(held, on="accession", how="anti")
    with lake.catalog() as catalog:
        answered = attempted(catalog, OWNERS)
    if answered.height:
        filings = filings.join(
            answered.select(pl.col("entity").alias("accession")), on="accession", how="anti"
        )
    return _eligible(lake, filings)


def pending_footnotes(lake: Lake) -> pl.DataFrame:
    """XML filings already stored whose footnotes have not been read."""
    names = _names(lake)
    if "filings" not in names or OWNERS not in names:
        return pl.DataFrame()
    xml = (
        lake.load(OWNERS, columns=["accession", "package"])
        .filter(pl.col("package").is_null())
        .select("accession")
        .unique()
    )
    if xml.is_empty():
        return xml
    if FOOTNOTES in names:
        held = lake.load(FOOTNOTES, columns=["accession"]).unique()
        xml = xml.join(held, on="accession", how="anti")
    with lake.catalog() as catalog:
        answered = attempted(catalog, FOOTNOTES)
    if answered.height:
        xml = xml.join(
            answered.select(pl.col("entity").alias("accession")), on="accession", how="anti"
        )
    if xml.is_empty():
        return xml
    filings = lake.load(
        "filings",
        columns=_FILING_COLUMNS,
        where=pl.col("accession").is_in(xml["accession"].implode()),
    ).unique("accession", keep="first", maintain_order=True)
    return (
        _eligible(lake, filings)
        .join(xml, on="accession", how="inner")
        .filter(pl.col("primary_document").str.ends_with(".xml"))
        .sort("filed", "accession")
    )


def _batch(
    lake, fetcher, report, queue, owed, limit, progress, *, backlog=None, deferred=0
) -> list[FetchError]:
    taken = owed if limit is None else owed.head(limit)
    before = owed.height if backlog is None else backlog
    requests = fetcher.requests.get(sec.NAME, 0)
    failed, empty = _write_filings(lake, fetcher, report, taken, progress)
    remaining = before - taken.height + len(failed)
    counts = {
        "before": before,
        "requested": taken.height,
        "http_attempts": fetcher.requests.get(sec.NAME, 0) - requests,
        "success": taken.height - len(failed) - empty,
        "empty": empty,
        "failed": len(failed),
        "deferred": deferred,
        "remaining": remaining,
        "delta": remaining - before,
    }
    report.insider_xml[queue] = counts
    summary = ", ".join(f"{key}={value}" for key, value in counts.items())
    report.notes.append(f"insider XML {queue}: {summary}")
    if failed:
        report.notes.append(f"insider XML {queue}: {failed[0]}")
    return failed


def _write_filings(lake, fetcher, report, taken, progress) -> tuple[list[FetchError], int]:
    failed = []
    empty = 0
    for start in range(0, taken.height, CHUNK):
        chunk = taken.slice(start, CHUNK)
        gathered = gather(fetcher, form345.Documents(chunk), pl.DataFrame())
        failed.extend(gathered.failed)
        empty += len(gathered.empty)
        rows = gathered.rows
        lines = owners = footnotes = pl.DataFrame()
        if rows.height:
            lines = rows.filter(pl.col("part") == "line").select(list(form345.TRANSACTIONS))
            owners = rows.filter(pl.col("part") == "owner").select(list(form345.OWNERS))
            footnotes = rows.filter(pl.col("part") == "footnote").select(list(form345.FOOTNOTES))
        stored = set()
        if lines.height:
            stored.update(lines["accession"].to_list())
        if owners.height:
            stored.update(owners["accession"].to_list())
        noted = set(footnotes["accession"].to_list()) if footnotes.height else set()
        answered = stored | noted
        cells = [
            (str(day.year), accession)
            for day, accession in chunk.select("filed", "accession").iter_rows()
            if accession in answered
        ]
        bare = [cell for cell in cells if cell[1] not in noted]
        no_owners = [cell for cell in cells if cell[1] not in stored]
        with lake_lock(lake.root), lake.write("insider-filings") as write:
            for name, part in ((DATASET, lines), (OWNERS, owners), (FOOTNOTES, footnotes)):
                if part.height and write.put(name, part) != part.height:
                    raise ValueError(f"{name}: XML rows rejected; batch not published")
            if gathered.empty or no_owners:
                write.empty(OWNERS, [*gathered.empty, *no_owners])
            if bare or gathered.empty:
                write.empty(FOOTNOTES, [*bare, *gathered.empty])
            commit = write.commit(message="insider transactions from filings")
        if commit is not None:
            report.commits.append(commit)
        progress(f"insider transactions: {start + chunk.height:,} of {taken.height:,} filings")
    return failed, empty
