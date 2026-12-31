"""Keeping the SEC datasets current: a first fill from the bulk files, then a day at a time.

``issuers``, ``filings`` and ``financial_facts`` are fetched; ``fundamentals``
is derived from the facts of the issuers that changed.

* **Fill.** With no filings stored, or the last one older than ``CATCH_UP``,
  the two nightly bulk files are read (about 3 GB, downloaded into the lake's
  staging directory and deleted after). Each batch of issuers is its own
  snapshot, so an interrupted fill keeps what it wrote.
* **Daily.** For each day from the last stored filing to yesterday, the form
  index says which followed issuers filed. Each of them is asked for its
  submissions; those that filed a periodic report are asked for their facts
  too. A report companyfacts leaves out is read from its own XBRL file.
  Also recover earlier filings newly disseminated in this index,
  without replacing previously stored historical submissions.

Which issuers are followed: every CIK a known security points to, and every
company on SEC's list of listed tickers, so a lake with no other source
still follows today's listed companies.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import polars as pl
from equitylake_core.coverage import attempted, label
from equitylake_core.lake import Commit, Lake
from equitylake_core.lock import lake_lock
from equitylake_core.source import Fetcher, FetchError, Request, gather

from usequity.calendar import edgar_open
from usequity.datasets import fundamentals
from usequity.datasets.filings import sec as filings_sec
from usequity.datasets.financial_facts import instance as instance_sec
from usequity.datasets.financial_facts import sec as facts_sec
from usequity.datasets.issuers.sec import CompanyTickers
from usequity.sources import sec

#: When EDGAR has surely published a day's index, counted from that day's start (UTC).
INDEX_READY = timedelta(hours=30)
#: Behind by more than this, a fill is cheaper than a day at a time.
CATCH_UP = timedelta(days=30)
#: Up to this many issuers, a fill asks for each instead of reading the 3 GB bulk files.
BY_ISSUER = 200
#: Issuers per staged file in a fill: of filings, and of facts (about 10,000 facts each).
BATCH = 2000
FACTS_BATCH = 400
#: Forms whose filing adds XBRL financial facts worth asking for.
PERIODIC = frozenset(
    {"10-K", "10-K/A", "10-Q", "10-Q/A", "20-F", "20-F/A", "40-F", "40-F/A", "10-KT", "10-QT"}
)
#: Filings read per snapshot when filling in facts; each file is up to 20 MB.
FILINGS_BATCH = 40
#: For how many days a daily run asks again for a report file it could not read.
RETRY_DAYS = 7
#: A filing that has no instance, or one that cannot be read: asking again will not help.
NO_INSTANCE = frozenset({404, instance_sec.UNREADABLE})
BULK_FILL = "bulk-fill"

ISSUER_SCHEMA = {
    "cik": pl.String,
    "name": pl.String,
    "entity_type": pl.String,
    "sic": pl.String,
    "sic_description": pl.String,
    "category": pl.String,
    "fiscal_year_end": pl.String,
    "state_of_incorporation": pl.String,
    "ein": pl.String,
    "tickers": pl.List(pl.String),
    "exchanges": pl.List(pl.String),
    "former_names": pl.List(pl.String),
}


@dataclass
class Report:
    commits: list[Commit] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    blocked: str | None = None


def sync(
    lake: Lake,
    fetcher: Fetcher,
    ciks: set[str],
    *,
    include_facts: bool,
    force_fill: bool | None,
    now: datetime,
    progress: Callable[[str], None],
) -> Report:
    """Fill a new or far-behind SEC scope, then process the remaining daily indexes."""
    last = last_indexed(lake, include_facts=include_facts)
    today = now.date()
    behind = last is None or today - last > CATCH_UP
    report = Report()
    if force_fill or (force_fill is None and behind):
        if len(ciks) <= BY_ISSUER:
            report = fill_issuers(
                lake, fetcher, ciks, include_facts=include_facts, now=now, progress=progress
            )
        else:
            progress(f"sec: filling from bulk files for {len(ciks):,} issuers")
            report = fill(lake, fetcher, ciks, include_facts=include_facts, progress=progress)
        last = last_indexed(lake, include_facts=include_facts)
    if last is not None:
        more = refresh(
            lake,
            fetcher,
            ciks,
            days_to_refresh(last, today),
            include_facts=include_facts,
            now=now,
            progress=progress,
        )
        report.commits.extend(more.commits)
        report.notes.extend(more.notes)
        report.blocked = more.blocked
    return report


def _issuers(rows: list[dict]) -> pl.DataFrame:
    return pl.DataFrame(rows, schema=ISSUER_SCHEMA).with_columns(source=pl.lit(sec.NAME))


def _with_filers_kept(lake: Lake, issuers: pl.DataFrame) -> pl.DataFrame:
    """*issuers*, plus the stored issuers no longer followed whose filings stay in the lake."""
    stored = Lake.load(lake, "issuers")
    if stored.is_empty():
        return issuers
    filers = Lake.load(lake, "filings", columns=["cik"])["cik"].unique()
    kept = stored.filter(
        ~pl.col("cik").is_in(issuers["cik"].implode()) & pl.col("cik").is_in(filers.implode())
    )
    return pl.concat([issuers, kept.select(issuers.columns)], how="vertical")


def _sourced(frames: list[pl.DataFrame], schema: dict) -> pl.DataFrame:
    frame = pl.concat(frames, how="vertical") if frames else pl.DataFrame(schema=schema)
    return frame.with_columns(source=pl.lit(sec.NAME))


def _gaps() -> pl.DataFrame:
    return pl.DataFrame({"period": ["write"], "entity": [""]})


def _gathered(fetcher: Fetcher, source) -> tuple[pl.DataFrame, list[FetchError]]:
    gathered = gather(fetcher, source, _gaps())
    return gathered.rows, gathered.failed


class _DayDocuments:
    """Submissions of the filers and company facts of the periodic ones.

    One gather, so both share SEC's eight requests in flight. A missing facts
    document (HTTP 404) is an issuer that filed without XBRL; the step decides
    that, this only parses.
    """

    def __init__(self, filers: list[str], periodic: list[str]):
        self.filers, self.periodic = list(filers), list(periodic)

    def plan(self, gaps: pl.DataFrame) -> list[Request]:
        del gaps
        return [filings_sec.submissions_request(cik) for cik in self.filers] + [
            facts_sec.companyfacts_request(cik) for cik in self.periodic
        ]

    def parse(self, request: Request, body: bytes) -> pl.DataFrame:
        if request.key.startswith("companyfacts/"):
            facts = facts_sec.parse_companyfacts(body)
            if facts.is_empty():
                return facts
            return facts.with_columns(pl.lit("fact").alias("row_kind"))
        return filings_sec.submissions_frame(body)


def followed(lake: Lake, fetcher: Fetcher, watchlist: list[str] | None = None) -> set[str]:
    """The CIKs the lake follows: those of known securities, and those SEC lists with a ticker.

    With *watchlist*, only the issuers of those tickers.
    """
    rows, failed = _gathered(fetcher, CompanyTickers())
    if failed:
        raise failed[0]
    listed = [(row["cik"], row["ticker"], row["exchange"]) for row in rows.iter_rows(named=True)]
    if watchlist is not None:
        wanted = {symbol.replace(".", "-") for symbol in watchlist} | set(watchlist)
        return {cik for cik, ticker, _ in listed if ticker in wanted}
    known = Lake.load(lake, "securities", columns=["cik"])["cik"].drop_nulls().to_list()
    ciks = {sec.cik10(cik) for cik in known if cik.isdigit()}
    return ciks | {cik for cik, _, _ in listed}


def last_indexed(lake: Lake, *, include_facts: bool = False) -> date | None:
    """The last disseminated day whose filings are all in the lake.

    Each day the daily refresh has gone through (and each day a fill
    covered) is recorded as a complete ``filings`` cell under that day's
    date. A lake filled before days were recorded falls back to the day
    before its last stored filing.
    """
    with lake.catalog() as catalog:
        attempts = attempted(catalog, "filings")
        facts = attempted(catalog, "financial_facts") if include_facts else None
    if attempts.filter((pl.col("period") == BULK_FILL) & (pl.col("outcome") == "partial")).height:
        return None
    filed_through = _last_indexed(lake, "filings", attempts)
    if facts is None:
        return filed_through
    facts_through = _last_indexed(lake, "financial_facts", facts)
    return min(filed_through, facts_through) if filed_through and facts_through else None


def _last_indexed(lake: Lake, dataset: str, attempts: pl.DataFrame) -> date | None:
    days = attempts.filter(
        (pl.col("outcome") == "complete") & pl.col("period").str.contains(r"^\d{4}-\d{2}-\d{2}$")
    )["period"]
    if days.len():
        return date.fromisoformat(days.max())
    last = last_filed(lake, dataset)
    return None if last is None else last - timedelta(days=1)


def mark_indexed(write, day: date, include_facts: bool) -> None:
    """Record that every filing disseminated on *day* is in the lake."""
    datasets = (
        ("issuers", "filings", "financial_facts") if include_facts else ("issuers", "filings")
    )
    for dataset in datasets:
        write.complete(dataset, [label("day", day)])


def fill_issuers(
    lake: Lake,
    fetcher: Fetcher,
    ciks: set[str],
    *,
    include_facts: bool = True,
    now: datetime | None = None,
    progress: Callable[[str], None] = lambda _line: None,
) -> Report:
    """Fill the SEC datasets for a few issuers by asking for each, instead of the bulk files."""
    report = Report()
    wanted = sorted(ciks)
    rows, failed = _gathered(fetcher, filings_sec.Submissions(wanted))
    if failed:
        raise failed[0]
    issuer_rows, filed, older = filings_sec.split_submissions(rows)
    filings = [] if filed.is_empty() else [filed]
    if older:
        older_rows, older_failed = _gathered(fetcher, filings_sec.OlderFilings(older))
        if older_failed:
            raise older_failed[0]
        if not older_rows.is_empty():
            filings.append(older_rows)
    facts = []
    if include_facts:
        fact_rows, fact_failed = _gathered(fetcher, facts_sec.CompanyFacts(wanted))
        hard = [exc for exc in fact_failed if exc.status != 404]
        if hard:
            raise hard[0]
        if not fact_rows.is_empty():
            facts.append(fact_rows)
    found = _sourced(facts, facts_sec.FACT_SCHEMA)
    submissions = _sourced(filings, filings_sec.FILING_SCHEMA)
    derived = _accepted_fundamentals(found, submissions)
    puts = {
        "issuers": _issuers(issuer_rows),
        "filings": submissions,
        "financial_facts": found,
        "fundamentals": derived,
    }
    today = (now or datetime.now(UTC)).date()
    # Each issuer's answer is current, so every day before today is in.
    commit = write_rows(
        lake,
        f"sec-issuers-{today:%Y%m%d}",
        puts,
        "sec (by issuer)",
        indexed=today - timedelta(days=1),
        include_facts=include_facts,
    )
    if commit is not None:
        report.commits.append(commit)
    progress(f"sec: {len(issuer_rows)} issuers, {found.height:,} facts")
    return report


def last_filed(lake: Lake, dataset: str = "filings") -> date | None:
    """The latest day a stored filing was filed on, or ``None``."""
    frame = Lake.load(lake, dataset, columns=["filed"])
    return frame["filed"].max() if frame.height else None


def write_rows(
    lake: Lake,
    run: str,
    puts: dict[str, pl.DataFrame],
    message: str,
    *,
    indexed: date | None = None,
    include_facts: bool = True,
) -> Commit | None:
    """Write *puts*; with *indexed*, record that day's filings as all in, even if nothing changed."""
    with lake.write(run) as write:
        for dataset, frame in puts.items():
            if frame.height:
                accepted = write.put(dataset, frame)
                if accepted != frame.height and accepted != frame.unique().height:
                    raise ValueError(
                        f"SEC {dataset} contains rejected rows; {run} was not committed"
                    )
        if indexed is not None:
            mark_indexed(write, indexed, include_facts)
        return write.commit(message=message)


def _accepted_fundamentals(facts: pl.DataFrame, filings: pl.DataFrame) -> pl.DataFrame:
    # Keep direct observations even when acceptance is unknown. A null
    # timestamp can never enter either side of a cumulative subtraction.
    keys = ["cik", "accession"]
    times = filings.select(*keys, "accepted_at").unique(keys, keep="last")
    relevant = facts.filter(pl.col("concept").is_in(fundamentals.concepts()))
    return canonical_vintages(fundamentals.derive(relevant.join(times, on=keys, how="left"))).drop(
        "accepted_at"
    )


def _derive_for(lake: Lake, fresh: pl.DataFrame, filed: pl.DataFrame) -> pl.DataFrame:
    concepts = fundamentals.concepts()
    history = Lake.load(
        lake,
        "financial_facts",
        where=pl.col("cik").is_in(fresh["cik"].unique().to_list())
        & pl.col("concept").is_in(concepts),
    )
    key = list(lake.registry["financial_facts"].key)
    relevant = fresh.filter(pl.col("concept").is_in(concepts))
    columns = list(facts_sec.FACT_SCHEMA)
    combined = pl.concat(
        [
            history.join(relevant.select(key), on=key, how="anti").select(columns),
            relevant.select(columns),
        ]
    )
    columns = ["cik", "accession", "accepted_at"]
    known = Lake.load(
        lake,
        "filings",
        columns=columns,
        where=pl.col("cik").is_in(fresh["cik"].unique().to_list()),
    )
    return _accepted_fundamentals(combined, pl.concat([known, filed.select(columns)]))


def fill(
    lake: Lake,
    fetcher: Fetcher,
    ciks: set[str],
    *,
    include_facts: bool = True,
    progress: Callable[[str], None] = lambda _line: None,
    download: Callable[..., int] | None = None,
) -> Report:
    """Fill the SEC datasets for *ciks* from the two bulk files.

    The bulk files are ordered by issuer and the tables are partitioned by
    year, so parsed issuers are first staged as Parquet; then each year is
    written once, as its own snapshot. Writing issuer batches straight into
    the lake would rewrite every year's file once per batch.
    """
    download = download or sec.download
    report = Report()
    policy = fetcher.policies[sec.NAME]
    parent = lake.root / "staging"
    parent.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix="sec-", dir=parent) as temp:
        staging = Path(temp)
        with lake.write("sec-fill-start") as write:
            write.partial("filings", [BULK_FILL])
            commit = write.commit(message="sec bulk fill in progress")
        if commit is not None:
            report.commits.append(commit)
        downloads = [("submissions.zip", sec.BULK_SUBMISSIONS_URL)]
        if include_facts:
            downloads.append(("companyfacts.zip", sec.BULK_FACTS_URL))
        for name, url in downloads:
            progress(f"sec: downloading {name}")
            size = download(policy, url, staging / name)
            progress(f"sec: {name} {size / 1e9:.2f} GB")

        issuer_rows = _stage_submissions(staging, ciks, progress)
        if include_facts:
            _stage_facts(staging, ciks, progress)
        with lake.write("sec-issuers-fill") as write:
            write.replace("issuers", _with_filers_kept(lake, _issuers(issuer_rows)))
            commit = write.commit(message="issuers (fill)")
        if commit is not None:
            report.commits.append(commit)
        for dataset, pattern in (
            ("filings", "filings-*.parquet"),
            ("financial_facts", "facts-*.parquet"),
            ("fundamentals", "fundamentals-*.parquet"),
        ):
            _write_by_partition(lake, dataset, staging, pattern, report, progress)
        # The nightly bulk files hold every day up to the one before the last filing in them.
        last = last_filed(lake)
        if last is not None:
            with lake.write("sec-fill-indexed") as write:
                mark_indexed(write, last - timedelta(days=1), include_facts)
                write.complete("filings", [BULK_FILL])
                commit = write.commit(message="sec fill: days covered")
            if commit is not None:
                report.commits.append(commit)
    return report


def _stage_submissions(staging: Path, ciks, progress) -> list[dict]:
    issuer_rows: list[dict] = []
    pending: list[pl.DataFrame] = []
    seen: set[str] = set()
    for cik, body in sec.bulk_members(staging / "submissions.zip", ciks, pages=True):
        if cik not in seen:
            if seen and len(seen) % BATCH == 0:
                _stage(
                    pending, filings_sec.FILING_SCHEMA, staging / f"filings-{len(seen):06d}.parquet"
                )
                pending = []
                progress(f"sec: parsed the filings of {len(seen):,} issuers")
            seen.add(cik)
        document = json.loads(body)
        if "filings" in document:
            issuer, rows, _older = filings_sec.parse_submissions(body)
            issuer_rows.append(issuer)
        else:
            rows = filings_sec.parse_filings(cik, document)
        pending.append(rows)
    _stage(pending, filings_sec.FILING_SCHEMA, staging / f"filings-{len(seen):06d}.parquet")
    return issuer_rows


def _stage_facts(staging: Path, ciks, progress) -> None:
    pending: list[pl.DataFrame] = []
    count = 0

    def flush() -> None:
        nonlocal pending
        facts = _stage(pending, facts_sec.FACT_SCHEMA, staging / f"facts-{count:06d}.parquet")
        # Every fact of an issuer is in one batch, so its fundamentals can be derived here.
        ciks_in_batch = facts["cik"].unique().implode()
        times = (
            pl.scan_parquet(staging / "filings-*.parquet")
            .select("cik", "accession", "accepted_at")
            .filter(pl.col("cik").is_in(ciks_in_batch))
            .collect()
        )
        derived = _accepted_fundamentals(facts, times)
        derived.write_parquet(staging / f"fundamentals-{count:06d}.parquet")
        progress(f"sec: parsed the facts of {count:,} issuers")
        pending = []

    for _cik, body in sec.bulk_members(staging / "companyfacts.zip", ciks):
        pending.append(facts_sec.parse_companyfacts(body))
        count += 1
        if count % FACTS_BATCH == 0:
            flush()
    flush()


def _stage(frames: list[pl.DataFrame], schema: dict, target: Path) -> pl.DataFrame:
    frame = _sourced(frames, schema)
    frame.write_parquet(target)
    return frame


def _write_by_partition(lake, dataset: str, staging: Path, pattern: str, report, progress) -> None:
    """Write every staged row of *dataset*, one partition (one year) per snapshot."""
    spec = lake.registry[dataset]
    files = sorted(staging.glob(pattern))
    if not files:
        return
    rows = pl.scan_parquet(files)
    years = rows.select(pl.col(spec.time).dt.year().unique()).collect().to_series().drop_nulls()
    for year in sorted(years.to_list()):
        part = rows.filter(pl.col(spec.time).dt.year() == year).collect()
        commit = write_rows(
            lake, f"sec-{dataset}-fill-{year}", {dataset: part}, f"{dataset} {year} (fill)"
        )
        if commit is not None:
            report.commits.append(commit)
        progress(f"sec: {dataset} {year}: {part.height:,} rows")


def _indexed_filings(
    lake: Lake,
    fetcher: Fetcher,
    lines: list[tuple[str, str, str]],
    day: date,
    filed: pl.DataFrame,
    older: list[str],
) -> tuple[pl.DataFrame, str | None]:
    """Reconcile the dissemination index, which can publish earlier filings today."""
    key = ["cik", "accession"]
    expected = pl.DataFrame(
        [(cik, acc) for _, cik, acc in lines], schema=key, orient="row"
    ).unique()
    current = filed.filter(pl.col("filed") >= day)
    owed = expected.join(current.select(key), on=key, how="anti")
    if owed.is_empty():
        return current, None
    held = Lake.load(
        lake, "filings", columns=key, where=pl.col("accession").is_in(owed["accession"].implode())
    )
    if held.height:
        owed = owed.join(held.select(key), on=key, how="anti")
    late = filed.join(owed, on=key, how="semi")
    missing = owed.join(late.select(key), on=key, how="anti")
    if missing.height:
        issuers = set(missing["cik"])
        names = sorted({name for name in older if name[3:13] in issuers})
        if names:
            pages, failed = _gathered(fetcher, filings_sec.OlderFilings(names))
            if failed:
                return current, f"older submissions unavailable ({failed[0]})"
            if pages.height:
                extra = pages.join(missing, on=key, how="semi").unique()
                late = pl.concat([late, extra])
                missing = missing.join(extra.select(key), on=key, how="anti")
    if missing.height:
        return current, f"{missing.height} indexed filing(s) missing from submissions"
    return pl.concat([current, late]), None


def refresh(
    lake: Lake,
    fetcher: Fetcher,
    ciks: set[str],
    days: Iterable[date],
    *,
    include_facts: bool = True,
    now: datetime | None = None,
    progress: Callable[[str], None] = lambda _line: None,
) -> Report:
    """Bring the SEC datasets up to date one disseminated day at a time, oldest first.

    A day is recorded as done only when everything it needs was fetched and
    written; the first day that cannot be finished stops the run, so the next
    one starts there. A missing index counts as empty only after the
    publication window and only on a known EDGAR closure. A report file that
    could not be read leaves its day done and is asked for again in the runs of
    the next :data:`RETRY_DAYS` days.
    """
    moment = now or datetime.now(UTC)
    report = Report()
    days = list(days)
    if days and include_facts:
        again = fill_unreported_facts(lake, fetcher, min(days) - timedelta(days=RETRY_DAYS))
        report.commits.extend(again.commits)
        report.notes.extend(again.notes)
    for day in days:
        began = time.monotonic()
        index_rows, index_failed = _gathered(fetcher, filings_sec.DailyIndex(day))
        if index_failed:
            exc = index_failed[0]
            published = datetime.combine(day, datetime.min.time(), UTC) + INDEX_READY
            if exc.status in (403, 404) and moment >= published and not edgar_open(day):
                # No filings disseminated that day (a weekend or a holiday).
                with lake.write(f"sec-{day:%Y%m%d}") as write:
                    mark_indexed(write, day, include_facts)
                    write.commit(message=f"sec {day}: no index")
                continue
            if exc.status in (403, 404) and moment < published:
                report.notes.append(f"sec {day}: index not published yet")
            else:
                report.blocked = f"sec {day}: no daily index ({exc}); the date remains open"
                report.notes.append(report.blocked)
            break
        lines = [
            (row["form"], row["cik"], row["accession"])
            for row in index_rows.iter_rows(named=True)
            if row["cik"] in ciks
        ]
        filers = sorted({cik for _, cik, _ in lines})
        periodic = (
            sorted({cik for form, cik, _ in lines if form in PERIODIC}) if include_facts else []
        )
        issuer_rows: list[dict] = []
        filing_frames: list[pl.DataFrame] = []
        fact_frames: list[pl.DataFrame] = []
        if filers:
            documents, doc_failed = _gathered(fetcher, _DayDocuments(filers, periodic))
            # A periodic report filed without XBRL has no facts to answer with.
            failed = [
                exc
                for exc in doc_failed
                if not (exc.request.key.startswith("companyfacts/") and exc.status == 404)
            ]
            if failed:
                report.blocked = (
                    f"sec {day}: stopped ({len(failed)} request(s) failed, first: {failed[0]}); "
                    "the day is asked for again next time"
                )
                report.notes.append(report.blocked)
                break
            issuers, filed, older = filings_sec.split_submissions(documents)
            selected, missing = _indexed_filings(lake, fetcher, lines, day, filed, older)
            if missing:
                report.blocked = f"sec {day}: {missing}; the date remains open"
                report.notes.append(report.blocked)
                break
            issuer_rows.extend(issuers)
            if not selected.is_empty():
                filing_frames.append(selected)
            if "row_kind" in documents.columns:
                facts = documents.filter(pl.col("row_kind") == "fact")
                if not facts.is_empty():
                    fact_frames.append(
                        facts.select(list(facts_sec.FACT_SCHEMA)).filter(pl.col("filed") >= day)
                    )
            if include_facts:
                own, unread = _facts_from_filings(fetcher, selected, fact_frames)
                hard = [exc for exc in unread if exc.status not in NO_INSTANCE]
                if hard:
                    # SEC can refuse one file for days; the rest of the day must not wait for it.
                    report.notes.append(
                        f"sec {day}: {len(hard)} filing(s) could not be read, first: {hard[0]}; "
                        f"asked for again for {RETRY_DAYS} days"
                    )
                if len(unread) > len(hard):
                    first = next(exc for exc in unread if exc.status in NO_INSTANCE)
                    report.notes.append(
                        f"sec {day}: {len(unread) - len(hard)} filing(s) have no readable facts "
                        f"of their own, first: {first}"
                    )
                if not own.is_empty():
                    fact_frames.append(own)
        fetched = time.monotonic()
        facts = _sourced(fact_frames, facts_sec.FACT_SCHEMA)
        filed = _sourced(filing_frames, filings_sec.FILING_SCHEMA)
        puts = {"issuers": _issuers(issuer_rows), "filings": filed, "financial_facts": facts}
        with lake_lock(lake.root):
            if facts.height:
                puts["fundamentals"] = _derive_for(lake, facts, filed)
            commit = write_rows(
                lake,
                f"sec-{day:%Y%m%d}",
                puts,
                f"sec {day}",
                indexed=day,
                include_facts=include_facts,
            )
        if commit is not None:
            report.commits.append(commit)
        progress(
            f"sec {day}: {len(filers):,} issuers filed, {filed.height:,} filings, "
            f"{facts.height:,} facts; asking {fetched - began:.0f} s, "
            f"writing {time.monotonic() - fetched:.0f} s"
        )
    return report


def _facts_from_filings(
    fetcher: Fetcher, filed: pl.DataFrame, held: list[pl.DataFrame]
) -> tuple[pl.DataFrame, list[FetchError]]:
    """The facts of the periodic reports in *filed* that none of *held* mentions.

    Companyfacts leaves some filings out for good, so those are read themselves.
    """
    owed = filed.filter(pl.col("form").is_in(list(PERIODIC)) & pl.col("is_inline_xbrl"))
    for facts in held:
        owed = owed.join(facts.select("accession").unique(), on="accession", how="anti")
    if owed.is_empty():
        return pl.DataFrame(schema=facts_sec.FACT_SCHEMA), []
    rows, failed = _gathered(fetcher, instance_sec.FilingFacts(owed))
    return (pl.DataFrame(schema=facts_sec.FACT_SCHEMA) if rows.is_empty() else rows), failed


def unreported_facts(lake: Lake, since: date) -> pl.DataFrame:
    """Stored periodic reports filed from *since* on, with XBRL, whose facts the lake lacks."""
    filed = Lake.load(
        lake,
        "filings",
        start=since,
        columns=["cik", "accession", "form", "filed", "primary_document", "is_inline_xbrl"],
        where=pl.col("form").is_in(list(PERIODIC)) & pl.col("is_inline_xbrl"),
    )
    held = Lake.load(lake, "financial_facts", start=since, columns=["accession"]).unique()
    return filed.join(held, on="accession", how="anti").sort("filed", "accession")


def fill_unreported_facts(
    lake: Lake,
    fetcher: Fetcher,
    since: date,
    *,
    progress: Callable[[str], None] = lambda _line: None,
) -> Report:
    """Read the filings companyfacts left out, a batch and a snapshot at a time.

    A filing that cannot be read is left for the next run; the others go on. When
    most of a batch fails, SEC is not answering and the run stops. A stopped run
    keeps what it wrote, and the next one asks only for the rest.
    """
    report = Report()
    unread: list[FetchError] = []
    owed = unreported_facts(lake, since)
    accessions = owed["accession"].unique(maintain_order=True)
    without = 0
    for start in range(0, len(accessions), FILINGS_BATCH):
        batch = owed.filter(
            pl.col("accession").is_in(accessions[start : start + FILINGS_BATCH].implode())
        )
        rows, failed = _gathered(fetcher, instance_sec.FilingFacts(batch))
        found = 0 if rows.is_empty() else rows["accession"].n_unique()
        if found:
            facts = _sourced([rows], facts_sec.FACT_SCHEMA)
            with lake_lock(lake.root):
                known = Lake.load(
                    lake,
                    "filings",
                    where=pl.col("accession").is_in(facts["accession"].unique().implode()),
                )
                puts = {"financial_facts": facts, "fundamentals": _derive_for(lake, facts, known)}
                run = f"sec-filing-facts-{batch['accession'][0]}"
                commit = write_rows(lake, run, puts, "sec: facts read from the filings")
            if commit is not None:
                report.commits.append(commit)
        hard = [exc for exc in failed if exc.status not in NO_INSTANCE]
        unread.extend(hard)
        if 2 * len(hard) > batch["accession"].n_unique():
            report.blocked = f"sec: stopped after {len(unread)} failed request(s), first: {hard[0]}"
            report.notes.append(report.blocked)
            break
        without += batch["accession"].n_unique() - found - len(hard)
        progress(
            f"sec: {min(start + FILINGS_BATCH, len(accessions)):,} of {len(accessions):,} filings"
        )
    if unread and report.blocked is None:
        report.blocked = f"sec: {len(unread)} filing(s) could not be read, first: {unread[0]}"
        report.notes.append(report.blocked)
    if without:
        report.notes.append(f"sec: {without:,} filing(s) have no readable facts of their own")
    return report


def days_to_refresh(last: date, today: date) -> list[date]:
    """The days after *last*, the last one done, up to yesterday."""
    return [last + timedelta(days=offset) for offset in range(1, (today - last).days)]


def referenced_filings(
    path: Path, missing: pl.DataFrame, *, cover: pl.DataFrame | None = None
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Recover acceptance times from an EDGAR bulk archive, never from filing dates.

    A cover page, ownership package or XBRL observation can concern a former
    listing no longer followed. Keep only the named filings. An accession can
    occur under multiple issuers, so the issuer, form and date must agree too.
    Returns the issuer headers and filings, without moving the index cursor.
    """
    from usequity.datasets.issuers.sec import parse_issuer

    keys = ["cik", "accession", "form", "filed"]
    wanted = missing.select(keys).drop_nulls().unique()
    wanted_ids = set(wanted["accession"])
    headers = {}
    frames = []
    for cik, body in sec.bulk_members(path, set(wanted["cik"]), pages=True):
        doc = json.loads(body)
        if "filings" in doc:
            header = parse_issuer(doc)
            if header["cik"] != cik:
                raise ValueError(f"Incorrect issuer in submissions file for {cik}")
            headers[cik] = header
            doc = doc["filings"].get("recent", {})
        if wanted_ids.isdisjoint(doc.get("accessionNumber") or []):
            continue
        frames.append(filings_sec.parse_filings(cik, doc))
    filings = (
        _sourced(frames, filings_sec.FILING_SCHEMA)
        .join(wanted, on=keys, how="semi")
        .drop_nulls("accepted_at")
        .unique()
        .sort(keys)
    )
    # SEC can list the same submission in two historical pages with a
    # different document size or path. Only retain fields that agree.
    submitted = filings.select("cik", "accession")
    repeated = submitted.is_duplicated()
    if repeated.any():
        signature = [*keys, "accepted_at"]
        repeated_rows = (
            filings.filter(repeated)
            .group_by(signature)
            .agg(
                pl.when(pl.col(c).n_unique() == 1).then(pl.col(c).first()).alias(c)
                for c in filings.columns
                if c not in signature
            )
        )
        unambiguous = repeated_rows.filter(
            ~repeated_rows.select("cik", "accession").is_duplicated()
        )
        filings = pl.concat([filings.filter(~repeated), unambiguous.select(filings.columns)]).sort(
            keys
        )
    if cover is not None:
        pending = wanted.join(submitted, on=["cik", "accession"], how="anti")
        extra = cover_references(cover, pending)
        filings = pl.concat([filings, extra.select(filings.columns)]).sort(keys)
    issuers = _issuers([headers[c] for c in sorted(set(filings["cik"])) if c in headers])
    return issuers, filings


def cover_references(cover: pl.DataFrame, missing: pl.DataFrame) -> pl.DataFrame:
    """Recover only fields actually published in the SEC cover-page package."""
    keys = ["cik", "accession", "filed", "form"]
    rows = (
        cover.select(*keys, "accepted_at")
        .drop_nulls()
        .unique()
        .join(missing.select(keys), on=keys, how="semi")
    )
    rows = rows.filter(~rows.select("cik", "accession").is_duplicated())
    return rows.select(
        [
            pl.col(c) if c in rows.columns else pl.lit(None, dtype=d).alias(c)
            for c, d in filings_sec.FILING_SCHEMA.items()
        ]
    ).with_columns(source=pl.lit(sec.NAME))


def canonical_vintages(rows: pl.DataFrame) -> pl.DataFrame:
    """Omit exact orphan copies when EDGAR has reissued a filing under a new accession.

    Never impute acceptance. Keep distinct unknown values, and all raw companyfacts.
    """
    if not rows["accepted_at"].null_count():
        return rows
    known = rows.filter(pl.col("accepted_at").is_not_null())
    keys = [c for c in rows.columns if c not in {"accession", "accepted_at"}]
    unknown = rows.filter(pl.col("accepted_at").is_null())
    peers = known.join(
        unknown.select("cik", "filed", "form"), on=["cik", "filed", "form"], how="semi"
    )
    if peers.is_empty():
        return rows
    return pl.concat([known, unknown.join(peers, on=keys, how="anti", nulls_equal=True)])
