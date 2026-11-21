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
  too. Only rows filed on or after the day are written, so a day touches the
  current year's partition and not the issuer's whole history.

Which issuers are followed: every CIK a known security points to, and every
company on SEC's list of listed tickers, so a lake with no other source
still follows today's listed companies.
"""

from __future__ import annotations

import json
import shutil
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import polars as pl
from equitylake_core.coverage import label
from equitylake_core.lake import Commit, Lake
from equitylake_core.source import Fetcher, FetchError

from usequity.datasets import fundamentals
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
}


@dataclass
class Report:
    commits: list[Commit] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _issuers(rows: list[dict]) -> pl.DataFrame:
    return pl.DataFrame(rows, schema=ISSUER_SCHEMA).with_columns(source=pl.lit(sec.NAME))


def _sourced(frames: list[pl.DataFrame], schema: dict) -> pl.DataFrame:
    frame = pl.concat(frames, how="vertical") if frames else pl.DataFrame(schema=schema)
    return frame.with_columns(source=pl.lit(sec.NAME))


def followed(lake: Lake, fetcher: Fetcher, watchlist: list[str] | None = None) -> set[str]:
    """The CIKs the lake follows: those of known securities, and those SEC lists with a ticker.

    With *watchlist*, only the issuers of those tickers.
    """
    listed = sec.parse_tickers(fetcher.fetch(sec.tickers_request()))
    if watchlist is not None:
        wanted = {symbol.replace(".", "-") for symbol in watchlist} | set(watchlist)
        return {cik for cik, ticker, _ in listed if ticker in wanted}
    known = Lake.load(lake, "securities", columns=["cik"])["cik"].drop_nulls().to_list()
    ciks = {sec.cik10(cik) for cik in known if cik.isdigit()}
    return ciks | {cik for cik, _, _ in listed}


def last_indexed(lake: Lake) -> date | None:
    """The last disseminated day whose filings are all in the lake.

    Each day the daily refresh has gone through (and each day a fill
    covered) is recorded as a complete ``filings`` cell under that day's
    date. A lake filled before days were recorded falls back to the day
    before its last stored filing.
    """
    from equitylake_core import coverage

    with lake.catalog() as catalog:
        attempts = coverage.attempted(catalog, "filings")
    days = attempts.filter(
        (pl.col("outcome") == "complete") & pl.col("period").str.contains(r"^\d{4}-\d{2}-\d{2}$")
    )["period"]
    if days.len():
        return date.fromisoformat(days.max())
    last = last_filed(lake)
    return None if last is None else last - timedelta(days=1)


def _done(write, day: date) -> None:
    """Record that every filing disseminated on *day* is in the lake."""
    for dataset in ("issuers", "filings", "financial_facts"):
        write.complete(dataset, [label("day", day)])


def fill_issuers(
    lake: Lake,
    fetcher: Fetcher,
    ciks: set[str],
    *,
    now: datetime | None = None,
    progress: Callable[[str], None] = lambda _line: None,
) -> Report:
    """Fill the SEC datasets for a few issuers by asking for each, instead of the bulk files."""
    report = Report()
    wanted = sorted(ciks)
    answers = fetcher.fetch_all([sec.submissions_request(cik) for cik in wanted])
    issuer_rows: list[dict] = []
    filings: list[pl.DataFrame] = []
    older: list[str] = []
    for cik, answer in zip(wanted, answers, strict=True):
        if isinstance(answer, FetchError):
            report.notes.append(f"sec {cik}: no submissions ({answer})")
            continue
        issuer, rows, pages = sec.parse_submissions(answer)
        issuer_rows.append(issuer)
        filings.append(rows)
        older.extend(pages)
    for name, answer in zip(
        older, fetcher.fetch_all([sec.submissions_page_request(n) for n in older]), strict=True
    ):
        if isinstance(answer, bytes):
            filings.append(sec.parse_filings(name[3:13], json.loads(answer)))
    facts = []
    for answer in fetcher.fetch_all([sec.companyfacts_request(cik) for cik in wanted]):
        if isinstance(answer, bytes):
            facts.append(sec.parse_companyfacts(answer))
    found = _sourced(facts, sec.FACT_SCHEMA)
    derived = fundamentals.derive(found.filter(pl.col("concept").is_in(fundamentals.concepts())))
    puts = {
        "issuers": _issuers(issuer_rows),
        "filings": _sourced(filings, sec.FILING_SCHEMA),
        "financial_facts": found,
    }
    today = (now or datetime.now(UTC)).date()
    # Each issuer's answer is current, so every day before today is in.
    commit = _write(
        lake,
        f"sec-issuers-{today:%Y%m%d}",
        puts,
        "sec (by issuer)",
        indexed=today - timedelta(days=1),
    )
    if commit is not None:
        report.commits.append(commit)
    commit = _write(
        lake, f"sec-fundamentals-{today:%Y%m%d}", {"fundamentals": derived}, "fundamentals"
    )
    if commit is not None:
        report.commits.append(commit)
    progress(f"sec: {len(issuer_rows)} issuers, {found.height:,} facts")
    return report


def last_filed(lake: Lake) -> date | None:
    """The latest day a stored filing was filed on, or ``None``."""
    frame = Lake.load(lake, "filings", columns=["filed"])
    return frame["filed"].max() if frame.height else None


def _write(
    lake: Lake,
    run: str,
    puts: dict[str, pl.DataFrame],
    message: str,
    *,
    indexed: date | None = None,
) -> Commit | None:
    """Write *puts*; with *indexed*, record that day's filings as all in, even if nothing changed."""
    with lake.write(run) as write:
        for dataset, frame in puts.items():
            if frame.height:
                write.put(dataset, frame)
        if indexed is not None:
            _done(write, indexed)
        return write.commit(message=message)


def _derive_for(lake: Lake, ciks: Iterable[str]) -> pl.DataFrame:
    wanted = sorted(set(ciks))
    if not wanted:
        return pl.DataFrame(schema=fundamentals.derive(pl.DataFrame()).schema)
    facts = Lake.load(
        lake,
        "financial_facts",
        where=pl.col("cik").is_in(wanted) & pl.col("concept").is_in(fundamentals.concepts()),
    )
    return fundamentals.derive(facts)


def fill(
    lake: Lake,
    fetcher: Fetcher,
    ciks: set[str],
    *,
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
    staging = lake.root / "staging" / "sec"
    if staging.exists():
        shutil.rmtree(staging)
    for name, url in (
        ("submissions.zip", sec.BULK_SUBMISSIONS_URL),
        ("companyfacts.zip", sec.BULK_FACTS_URL),
    ):
        progress(f"sec: downloading {name}")
        size = download(policy, url, staging / name)
        progress(f"sec: {name} {size / 1e9:.2f} GB")
    try:
        issuer_rows = _stage_submissions(staging, ciks, progress)
        _stage_facts(staging, ciks, progress)
        with lake.write("sec-issuers-fill") as write:
            write.replace("issuers", _issuers(issuer_rows))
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
                _done(write, last - timedelta(days=1))
                commit = write.commit(message="sec fill: days covered")
            if commit is not None:
                report.commits.append(commit)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return report


def _stage_submissions(staging: Path, ciks, progress) -> list[dict]:
    issuer_rows: list[dict] = []
    pending: list[pl.DataFrame] = []
    seen: set[str] = set()
    for cik, body in sec.bulk_members(staging / "submissions.zip", ciks, pages=True):
        if cik not in seen:
            if seen and len(seen) % BATCH == 0:
                _stage(pending, sec.FILING_SCHEMA, staging / f"filings-{len(seen):06d}.parquet")
                pending = []
                progress(f"sec: parsed the filings of {len(seen):,} issuers")
            seen.add(cik)
        document = json.loads(body)
        if "filings" in document:
            issuer, rows, _older = sec.parse_submissions(body)
            issuer_rows.append(issuer)
        else:
            rows = sec.parse_filings(cik, document)
        pending.append(rows)
    _stage(pending, sec.FILING_SCHEMA, staging / f"filings-{len(seen):06d}.parquet")
    return issuer_rows


def _stage_facts(staging: Path, ciks, progress) -> None:
    pending: list[pl.DataFrame] = []
    count = 0

    def flush() -> None:
        nonlocal pending
        facts = _stage(pending, sec.FACT_SCHEMA, staging / f"facts-{count:06d}.parquet")
        # Every fact of an issuer is in one batch, so its fundamentals can be derived here.
        derived = fundamentals.derive(
            facts.filter(pl.col("concept").is_in(fundamentals.concepts()))
        )
        derived.write_parquet(staging / f"fundamentals-{count:06d}.parquet")
        progress(f"sec: parsed the facts of {count:,} issuers")
        pending = []

    for _cik, body in sec.bulk_members(staging / "companyfacts.zip", ciks):
        pending.append(sec.parse_companyfacts(body))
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
        commit = _write(
            lake, f"sec-{dataset}-fill-{year}", {dataset: part}, f"{dataset} {year} (fill)"
        )
        if commit is not None:
            report.commits.append(commit)
        progress(f"sec: {dataset} {year}: {part.height:,} rows")


def refresh(
    lake: Lake,
    fetcher: Fetcher,
    ciks: set[str],
    days: Iterable[date],
    *,
    now: datetime | None = None,
    progress: Callable[[str], None] = lambda _line: None,
) -> Report:
    """Bring the SEC datasets up to date one disseminated day at a time, oldest first.

    A day is recorded as done only when everything it needs was fetched and
    written; the first day that cannot be finished stops the run, so the next
    one starts there. EDGAR publishes a day's index at about 03:00 UTC the
    next day: a missing index is a weekend or holiday only once that is
    ``INDEX_READY`` behind; before, it is not out yet.
    """
    moment = now or datetime.now(UTC)
    report = Report()
    for day in days:
        began = time.monotonic()
        request = sec.daily_index_request(day)
        try:
            body = fetcher.fetch(request)
        except FetchError as exc:
            published = datetime.combine(day, datetime.min.time(), UTC) + INDEX_READY
            if exc.status in (403, 404) and moment >= published:
                # No filings disseminated that day (a weekend or a holiday).
                with lake.write(f"sec-{day:%Y%m%d}") as write:
                    _done(write, day)
                    write.commit(message=f"sec {day}: no index")
                continue
            if exc.status in (403, 404):
                report.notes.append(f"sec {day}: index not published yet")
            else:
                report.notes.append(f"sec {day}: no daily index ({exc})")
            break
        lines = [line for line in sec.parse_daily_index(body) if line[1] in ciks]
        filers = sorted({cik for _, cik, _ in lines})
        periodic = sorted({cik for form, cik, _ in lines if form in PERIODIC})
        issuer_rows: list[dict] = []
        filing_frames: list[pl.DataFrame] = []
        fact_frames: list[pl.DataFrame] = []
        answers = fetcher.fetch_all(
            [sec.submissions_request(cik) for cik in filers]
            + [sec.companyfacts_request(cik) for cik in periodic]
        )
        # A periodic report filed without XBRL has no facts to answer with.
        failed = [
            answer
            for i, answer in enumerate(answers)
            if isinstance(answer, FetchError) and not (i >= len(filers) and answer.status == 404)
        ]
        if failed:
            report.notes.append(
                f"sec {day}: stopped ({len(failed)} request(s) failed, first: {failed[0]}); "
                "the day is asked for again next time"
            )
            break
        for answer in answers[: len(filers)]:
            issuer, rows, _older = sec.parse_submissions(answer)
            issuer_rows.append(issuer)
            filing_frames.append(rows.filter(pl.col("filed") >= day))
        for answer in answers[len(filers) :]:
            if isinstance(answer, bytes):
                fact_frames.append(sec.parse_companyfacts(answer).filter(pl.col("filed") >= day))
        fetched = time.monotonic()
        facts = _sourced(fact_frames, sec.FACT_SCHEMA)
        filed = _sourced(filing_frames, sec.FILING_SCHEMA)
        puts = {"issuers": _issuers(issuer_rows), "filings": filed, "financial_facts": facts}
        commit = _write(lake, f"sec-{day:%Y%m%d}", puts, f"sec {day}", indexed=day)
        if commit is not None:
            report.commits.append(commit)
        if facts.height:
            changed = set(facts["cik"].unique().to_list())
            commit = _write(
                lake,
                f"sec-fundamentals-{day:%Y%m%d}",
                {"fundamentals": _derive_for(lake, changed)},
                f"fundamentals {day}",
            )
            if commit is not None:
                report.commits.append(commit)
        progress(
            f"sec {day}: {len(filers):,} issuers filed, {filed.height:,} filings, "
            f"{facts.height:,} facts; asking {fetched - began:.0f} s, "
            f"writing {time.monotonic() - fetched:.0f} s"
        )
    return report


def days_to_refresh(last: date, today: date) -> list[date]:
    """The days after *last*, the last one done, up to yesterday."""
    return [last + timedelta(days=offset) for offset in range(1, (today - last).days)]
