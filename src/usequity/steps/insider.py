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
XML filings already stored without footnotes are read again with whatever
budget the run has left.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

import polars as pl
from equitylake_core.coverage import attempted
from equitylake_core.lake import Lake
from equitylake_core.lock import lake_lock
from equitylake_core.source import Fetcher, gather

from usequity.datasets.insider_transactions import sec as form345
from usequity.health import Report
from usequity.sources import sec

DATASET = "insider_transactions"
OWNERS = "insider_owners"
FOOTNOTES = "insider_footnotes"
#: Ownership XML became mandatory on this day; earlier paper filings are not read.
XML_FROM = date(2003, 6, 30)
#: Filings read from their XML in one run: SEC takes about 600 ownership filings
#: a day, so a run keeps up, and the first catches up on a quarter in a few.
PER_RUN = 5000
#: Filings written per snapshot, so a stopped run keeps what it read.
CHUNK = 1000
_FILING_COLUMNS = ["cik", "accession", "form", "filed", "primary_document"]


def done(lake: Lake) -> set[str]:
    """The quarters already read."""
    with lake.catalog() as catalog:
        checks = attempted(catalog, DATASET)
    return set(checks.filter(pl.col("outcome") == "complete")["period"].to_list())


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
    owed = [quarter for quarter in listed if quarter not in read or quarter not in noted]
    if owed and not _read_quarters(lake, fetcher, report, owed, listed, download, progress):
        return
    read |= set(owed)
    if not read:
        return
    budget = limit
    taken = _read_filings(lake, fetcher, report, after(max(read)), None, budget, progress)
    if budget is not None:
        budget -= taken
    if budget is None or budget > 0:
        taken = _read_filings(lake, fetcher, report, XML_FROM, date(2005, 12, 31), budget, progress)
        if budget is not None:
            budget -= taken
    if budget is None or budget > 0:
        _read_footnote_filings(lake, fetcher, report, budget, progress)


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
    return filings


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
    filings = lake.load("filings", columns=_FILING_COLUMNS).unique(
        "accession", keep="first", maintain_order=True
    )
    return (
        filings.join(xml, on="accession", how="inner")
        .filter(pl.col("primary_document").str.ends_with(".xml"))
        .sort("filed", "accession")
    )


def _read_filings(lake, fetcher, report, since, until, limit, progress) -> int:
    if limit == 0:
        return 0
    owed = pending(lake, since, until)
    if owed.is_empty():
        return 0
    taken = owed if limit is None else owed.head(limit)
    _write_filings(lake, fetcher, report, taken, progress)
    left = owed.height - taken.height
    label = f"since {since}" if until is None else f"from {since} to {until}"
    report.notes.append(
        f"insider transactions: {taken.height:,} filing(s) read {label}"
        + (f", {left:,} left for later runs" if left else "")
    )
    return taken.height


def _read_footnote_filings(lake, fetcher, report, limit, progress) -> int:
    if limit == 0:
        return 0
    owed = pending_footnotes(lake)
    if owed.is_empty():
        return 0
    taken = owed if limit is None else owed.head(limit)
    _write_filings(lake, fetcher, report, taken, progress)
    left = owed.height - taken.height
    report.notes.append(
        f"insider footnotes: {taken.height:,} filing(s) read"
        + (f", {left:,} left for later runs" if left else "")
    )
    return taken.height


def _write_filings(lake, fetcher, report, taken, progress) -> None:
    failed = []
    for start in range(0, taken.height, CHUNK):
        chunk = taken.slice(start, CHUNK)
        gathered = gather(fetcher, form345.Documents(chunk), pl.DataFrame())
        failed.extend(gathered.failed)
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
        bare = [
            (str(row["filed"])[:4], row["accession"])
            for row in chunk.iter_rows(named=True)
            if row["accession"] in stored and row["accession"] not in noted
        ]
        with lake_lock(lake.root), lake.write("insider-filings") as write:
            if lines.height:
                write.put(DATASET, lines)
            if owners.height:
                write.put(OWNERS, owners)
            if footnotes.height:
                write.put(FOOTNOTES, footnotes)
            if gathered.empty:
                write.empty(OWNERS, gathered.empty)
            if bare:
                write.empty(FOOTNOTES, bare)
            commit = write.commit(message="insider transactions from filings")
        if commit is not None:
            report.commits.append(commit)
        progress(f"insider transactions: {start + chunk.height:,} of {taken.height:,} filings")
    if failed:
        report.failures.append(
            f"insider transactions: {len(failed)} filing(s) not read ({failed[0]})"
        )
