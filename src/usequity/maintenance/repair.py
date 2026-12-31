"""Applying today's rules to rows stored under yesterday's.

A parser or rule fix changes what new rows look like; the rows already
stored keep the old answer until something applies the fix to them. For
``daily_bars`` that is:

* symbols the lake no longer accepts (exchange test issues) are removed;
* ``cross_source_divergence`` is recomputed for every session whose
  second-source answer (Massive's grouped bars) is in the raw archive, so
  the check is replayed over what Massive said then, not asked again.

Rows of other sessions keep their flags. The table is replaced in one
snapshot, and only if something changed. Before it is, every stored row the
replacement drops or changes is written as it was to
``repairs/removed/<dataset>/<run>.parquet`` (``REMOVED``), so a repair can be
undone after retention has expired the snapshots that held them. The
revision records how many rows were kept and where.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path

import polars as pl
from equitylake_core.lake import Commit, Lake
from equitylake_core.lock import lake_lock
from equitylake_core.raw import RawArchive
from equitylake_core.repairs import REMOVED, keep_removed
from equitylake_core.source import FetchError

from usequity.datasets.corporate_actions import source as actions
from usequity.datasets.corporate_actions.massive import parse_splits
from usequity.datasets.daily_bars import coverage
from usequity.datasets.daily_bars.massive import GroupedDaily, grouped_request
from usequity.datasets.daily_bars.source import DIVERGENCE, flags_against
from usequity.datasets.fundamentals import pit
from usequity.health import Report
from usequity.query import sql
from usequity.sources import alpaca, massive
from usequity.steps.run import finish_prices
from usequity.symbols import plain

__all__ = [
    "REMOVED",
    "Repair",
    "daily_bars",
    "filing_facts",
    "filing_references",
    "fundamentals",
    "keep_removed",
    "reverse_split_history",
]


def _archived_splits(archive: RawArchive) -> pl.DataFrame:
    """Replay complete Massive walks in capture order, including withdrawals.

    A retry can leave partial pages in the archive. A later successful query
    replaces its entire date window, including rows omitted from that answer.
    """
    store = archive.store
    records = sorted(
        (r for _, r in store.sidecars("splits", massive.NAME) if r["response_status"] == 200),
        key=lambda r: r["captured_at"],
    )
    current = None
    walk = None
    pages: list[pl.DataFrame] = []
    for record in records:
        key, _, page = record["request_key"].partition("#")
        if not page:
            walk, pages = key, []
        elif walk != key or int(page) != len(pages) + 1:
            walk = None
            continue
        body = store.read(record)
        pages.append(parse_splits(body))
        if json.loads(body).get("next_url"):
            continue
        walk = None
        since = key.removeprefix("splits/")
        if since == "all":
            current = pl.concat(pages)
        elif current is not None:
            kept = current.filter(pl.col("ex_date") < date.fromisoformat(since))
            current = pl.concat([kept, *pages])
    if current is None or current.is_empty():
        raise ValueError("no complete Massive split history in the raw archive")
    if current["action_id"].null_count():
        raise ValueError("an archived Massive split has no action id")
    return current.unique("action_id", keep="last", maintain_order=True)


def reverse_split_history(lake: Lake, *, before: date) -> pl.DataFrame:
    """Propose a lossless backfill of Massive reverse splits strictly before a cutoff.

    Read only. Inspect the proposal and rebuild factors and returns from it
    before publishing. The normal two-week refresh cannot repair older gaps.
    """
    page = _archived_splits(RawArchive(lake.root))
    snapshot = lake.snapshot()
    history = Lake.load(lake, "security_attributes", snapshot=snapshot)
    stored = Lake.load(lake, "corporate_actions", snapshot=snapshot)
    reverse = pl.col("action_type") == "reverse_split"
    target = reverse & (pl.col("source") == massive.NAME) & (pl.col("ex_date") < before)
    fresh = actions.number(actions.tickers_on(history, actions._splits(page).filter(target)))
    existing = stored.filter(target)
    terms = ["symbol", "ex_date", "split_from", "split_to"]
    if existing.join(fresh, on=terms, how="anti").height:
        raise ValueError("archived reverse splits disagree with stored history")
    missing = fresh.join(existing, on=terms, how="anti")
    if missing.is_empty():
        return stored
    family = stored.filter(pl.col("action_type").is_in(actions.SHARE_ACTIONS))
    paired = actions.number(pl.concat([family, missing.select(family.columns)]).drop("seq"))
    restored = pl.concat([stored.filter(~reverse), paired.filter(reverse).select(stored.columns)])
    if restored.height != stored.height + missing.height:
        raise ValueError("unexpected loss while reconciling historical reverse splits")
    return restored.sort("ex_date", "symbol", "action_type", "seq")


@dataclass
class Repair:
    commit: Commit | None = None
    removed: dict[str, int] = field(default_factory=dict)
    reflagged_sessions: int = 0
    flags_before: int = 0
    flags_after: int = 0
    missing: dict[date, int] = field(default_factory=dict)
    checked_sessions: int = 0
    #: Where the rows the repair dropped or changed were kept, and how many.
    kept: Path | None = None
    kept_rows: int = 0
    rebuilt: list[Commit] = field(default_factory=list)


def daily_bars(lake: Lake, *, coverage_only: bool = False) -> Repair:
    with lake_lock(lake.root):
        result = _repair(lake, coverage_only)
        if not coverage_only:
            report = Report()
            finish_prices(lake, report)
            result.rebuilt = report.commits
        return result


def _repair(lake: Lake, coverage_only: bool) -> Repair:
    found = Repair()
    archive = RawArchive(lake.root)
    answers: dict[date, dict] = {}
    for entry in archive.entries(massive.NAME):
        if entry["key"].startswith("grouped/") and entry["status"] == 200:
            answers[date.fromisoformat(entry["key"].split("/", 1)[1])] = entry
    if coverage_only:
        if not answers:
            return found
        bars = Lake.load(
            lake,
            "daily_bars",
            start=min(answers),
            end=max(answers),
            columns=["trade_date", "symbol", "source"],
        )
    else:
        bars = Lake.load(lake, "daily_bars")
    if bars.is_empty():
        return found
    allowed = pl.col("symbol").map_elements(plain, return_dtype=pl.Boolean)
    kept = bars.filter(allowed)
    if not coverage_only:
        found.removed = dict(bars.filter(~allowed).group_by("symbol").len().iter_rows())
        found.flags_before = kept.filter(pl.col("flags").list.contains(DIVERGENCE)).height
    references = []
    for day, entry in answers.items():
        try:
            rows = GroupedDaily().parse(grouped_request(day), archive.body(massive.NAME, entry))
        except FetchError:
            # A failed discovery cannot discharge a pending session on replay.
            continue
        references.append(rows.with_columns(trade_date=pl.lit(day)))
    changes: dict[date, set[str] | None] = {}
    prior = coverage.pending(lake)
    if references:
        reference = pl.concat(references).unique(["trade_date", "symbol"], keep="last")
        dates = reference["trade_date"].unique().to_list()
        replay = (pl.col("source") == alpaca.NAME) & pl.col("trade_date").is_in(dates)
        stored = coverage.symbols_by_day(kept.filter(replay).select("trade_date", "symbol"))
        expected = coverage.symbols_by_day(
            reference.filter(pl.col("symbol").map_elements(plain, return_dtype=pl.Boolean))
        )
        # The live fetcher rejects references which omit a stored symbol.
        # Apply the same rule to the archive before changing flags or clearing debt.
        days = {d for d in expected.keys() & stored.keys() if stored[d] <= expected[d]}
        found.checked_sessions = len(days)
        for day in sorted(days):
            missing = (expected[day] | {s for s in prior.get(day, ()) if plain(s)}) - stored[day]
            changes[day] = missing or None
            if missing:
                found.missing[day] = len(missing)
        if not coverage_only and days:
            replay = (pl.col("source") == alpaca.NAME) & pl.col("trade_date").is_in(sorted(days))
            joined = kept.join(
                reference,
                on=["trade_date", "symbol"],
                how="left",
                suffix="_reference",
                maintain_order="left",
            )
            recomputed = flags_against(close="last")
            others = pl.col("flags").list.set_difference(pl.lit([DIVERGENCE]))
            kept = joined.with_columns(
                flags=pl.when(replay)
                .then(others.list.concat(recomputed))
                .otherwise(pl.col("flags"))
            ).select(bars.columns)
            found.reflagged_sessions = len(days)
    if not coverage_only:
        found.flags_after = kept.filter(pl.col("flags").list.contains(DIVERGENCE)).height
    run = f"repair-daily-bars-{datetime.now(UTC):%Y%m%dT%H%M%S}"
    with lake.write(run) as write:
        if not coverage_only and (
            found.removed or not kept["flags"].equals(bars["flags"], null_equal=True)
        ):
            found.kept, found.kept_rows = write.keep_removed("daily_bars", bars, kept)
            write.replace("daily_bars", kept)
        for day, missing in changes.items():
            coverage.record(write, day, prior.get(day), missing)
        found.commit = write.commit(message="daily_bars: today's rules on stored rows")
    return found


#: How many shares of the issuers :func:`fundamentals` derives one after another.
ISSUER_PARTS = 16


def fundamentals(lake: Lake) -> Commit | None:
    """Replace all filing vintages together, removing unprovable pre-v2 differences."""
    from usequity.steps.sec import canonical_vintages

    with lake_lock(lake.root), lake.write("fundamentals-v2") as write:
        with sql.views(lake) as found:
            if not {"financial_facts", "filings"} <= set(found.datasets):
                raise ValueError("rebuilding fundamentals requires financial_facts and filings")
            if "fundamentals" in found.unreadable:
                raise ValueError(found.unreadable["fundamentals"])
            # Refuse to discard the history of a partially imported issuer.
            missing = found.value("""
                SELECT count(*) FROM fundamentals d ANTI JOIN financial_facts f
                    ON d.cik=f.cik AND d.accession=f.accession AND d.concept=f.concept
                   AND d.unit=f.unit AND d.period_end=f.period_end
                   AND f.taxonomy IN ('us-gaap', 'ifrs-full')
            """)
            if missing:
                raise ValueError(
                    f"{missing} fundamentals lack source facts; finish the SEC fill first"
                )
            # Every rule stays within one issuer, so a share of them at a time gives
            # the same rows; all at once needs more memory than a job may take.
            for part in range(ISSUER_PARTS):
                share = f"WHERE hash(cik) % {ISSUER_PARTS} = {part}"
                query = pit.vintages(
                    f"(SELECT * FROM filings {share})",
                    keep_unknown=True,
                    facts=f"(SELECT * FROM financial_facts {share})",
                )
                rows = canonical_vintages(found.frame(query)).drop("accepted_at")
                take = write.put if part else write.replace
                if take("fundamentals", rows) != rows.height:
                    raise ValueError("fundamentals: derived rows were rejected")
        return write.commit(message="fundamentals v2: EDGAR acceptance order")


def filing_facts(lake: Lake, since: date, progress=lambda _line: None):
    """Read the XBRL file of each stored report whose facts companyfacts left out."""
    from usequity.steps import sec as sec_step
    from usequity.steps.run import fetcher_for

    fetcher = fetcher_for(lake)
    if fetcher is None or sec_step.sec.NAME not in fetcher.policies:
        raise ValueError("reading filings needs SEC; set its user_agent first")
    return sec_step.fill_unreported_facts(lake, fetcher, since, progress=progress)


def filing_references(lake: Lake, submissions: Path) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Propose new issuer and filing rows for historical references in one snapshot.

    Read only. Use SEC submissions.zip including its older filing pages.
    A cover-page acceptance serves only for references missing from that archive.
    Do not replace current issuer metadata or advance the daily filing cursor.
    """
    from usequity.steps.sec import referenced_filings

    with sql.views(lake) as found:
        present = set(found.datasets)
        # An ownership report without any transactions can still have
        # reporting owners and footnotes. Follow each acceptance lookup.
        dependent = {
            name
            for name in present
            if getattr(lake.registry[name].available, "dataset", None) == "filings"
            and {"cik", "accession", "form", "filed"} <= set(lake.registry[name].columns)
        }
        dependent.update(present & {"cover_pages"})
        if not dependent or not {"filings", "issuers"} <= present:
            raise ValueError("filing repair requires SEC filings, issuers and a referencing table")
        wanted = found.frame(
            " UNION ".join(
                f"SELECT DISTINCT cik,accession,form,filed FROM {name} ANTI JOIN filings USING(cik,accession)"
                for name in sorted(dependent)
            )
        )
        cover = (
            found.frame(
                "SELECT cik,accession,form,filed,accepted_at FROM cover_pages ANTI JOIN filings USING(cik,accession)"
            )
            if "cover_pages" in present
            else None
        )
        existing = found.frame("SELECT cik FROM issuers")
    headers, rows = referenced_filings(submissions, wanted, cover=cover)
    all_issuers = pl.concat([existing, headers.select("cik")])
    return headers.join(existing, on="cik", how="anti"), rows.join(
        all_issuers, on="cik", how="semi"
    )
