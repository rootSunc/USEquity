"""Checks a lake's stored rows at one snapshot, for `useq check`.

Each dataset: its rows, a digest of them, keys stored twice, and rows its
rules refuse now (a rule added after they were written). Across datasets: the
invariants the derived tables promise each other. With the latest snapshot,
also the cells the coverage ledger still owes, and the last sessions' kept
answers replayed against the rows published from them (:mod:`usequity.diagnostics.replay`).
Read-only: nothing is fetched or written.

A digest is the sum of a hash of every row, so it does not depend on row
order; two lakes or two snapshots with the same digest hold the same rows.
It is DuckDB's hash, so compare digests made by the same DuckDB version.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from statistics import median

from equitylake_core.catalog import quote_identifier
from equitylake_core.files import write_json_atomic
from equitylake_core.findings import checked_findings, finding
from equitylake_core.lake import Lake

from usequity import access, health
from usequity.datasets.security_events.spec import DELISTING
from usequity.diagnostics import quality, replay
from usequity.query.sql import Views, views
from usequity.schedule import sync_window
from usequity.steps import derivations

#: An interval of ``security_attributes`` holding *day* under *symbol*; an
#: unknown start holds every day before the end.
_HOLDS = (
    "a.symbol = {symbol} AND (a.start_date IS NULL OR a.start_date <= {day}) "
    "AND (a.end_date IS NULL OR a.end_date >= {day})"
)


@dataclass(frozen=True)
class Check:
    name: str
    #: ``ok``, ``warn``, ``fail`` or ``info``.
    state: str
    detail: str
    pending_sync: dict[str, str] = field(default_factory=dict, hash=False)


#: Display state to the core finding severity. A passing check is ``info`` with ``passed``.
_SEVERITY = {"fail": "error", "warn": "warning", "ok": "info", "info": "info"}
_STATE = {"error": "fail", "warning": "warn", "info": "info"}


def as_finding(check: Check, *, dataset: str = "lake") -> dict:
    """One check as a core finding."""
    extra = {"passed": True} if check.state == "ok" else {}
    if check.pending_sync:
        extra["pending_sync"] = check.pending_sync
    return finding(
        dataset=dataset,
        check=check.name,
        severity=_SEVERITY[check.state],
        message=check.detail,
        **extra,
    )


def as_check(item: dict) -> Check:
    """The console and CLI line for one finding."""
    state = "ok" if item.get("passed") else _STATE[item["severity"]]
    return Check(item["check"], state, item["message"], item.get("pending_sync", {}))


@dataclass(frozen=True)
class Table:
    """One dataset as stored at the snapshot."""

    dataset: str
    rows: int
    digest: str
    #: Keys stored more than once.
    repeated: int
    #: Rule name to the rows it refuses.
    refused: dict[str, int]


#: Where a whole-lake check is kept for the console, under the lake.
REPORT = Path("logs") / "verify.json"


@dataclass(frozen=True)
class Verification:
    snapshot: int
    tables: list[Table]
    findings: list[dict]
    at: datetime = field(default_factory=lambda: datetime.now(UTC))
    breakdown: dict[str, list[dict]] = field(default_factory=dict)
    replay: list[dict] = field(default_factory=list)
    current_snapshot: int | None = None

    @property
    def checks(self) -> list[Check]:
        return [as_check(item) for item in self.findings]

    @property
    def failed(self) -> list[str]:
        return [item["check"] for item in self.findings if item["severity"] == "error"]


def _table(found: Views, lake: Lake, name: str) -> Table:
    spec = lake.registry[name]
    view = quote_identifier(name)
    row = ", ".join(quote_identifier(column) for column in spec.columns)
    refusals = [
        f"count(*) FILTER (WHERE NOT ({rule.ok})) AS {quote_identifier(rule.name)}"
        for rule in spec.rules
    ]
    totals = found.con.execute(
        "SELECT count(*), "
        # A HUGEINT sum cannot overflow; the digest is its low 64 bits.
        f"coalesce(sum(hash(struct_pack({row}))::HUGEINT), 0) % 18446744073709551616"
        + "".join(f", {refusal}" for refusal in refusals)
        + f" FROM {view}"
    ).fetchall()[0]
    key = ", ".join(quote_identifier(column) for column in spec.key)
    repeated = found.value(
        f"SELECT count(*) FROM (SELECT 1 FROM {view} GROUP BY {key} HAVING count(*) > 1)"
    )
    return Table(
        name,
        int(totals[0]),
        f"{int(totals[1]):016x}",
        int(repeated or 0),
        {rule.name: int(n) for rule, n in zip(spec.rules, totals[2:], strict=True) if n},
    )


def _count(found: Views, sql: str) -> int:
    return int(found.value(sql) or 0)


def _invariants(found: Views) -> list[Check]:
    """What the derived tables promise each other, for the datasets that are there."""
    have = set(found.datasets)
    checks: list[Check] = []
    if "corporate_actions" in have:
        # A rolling refresh can leave entire older years missing even when
        # every stored row passes its own rules. Test years with both feeds.
        gaps = found.con.execute(
            """SELECT year(ex_date) AS y FROM corporate_actions
               WHERE action_type IN ('split', 'stock_dividend', 'reverse_split')
               GROUP BY y
               HAVING countif(source = 'massive') > 0
                  AND countif(source = 'alpaca' AND action_type = 'reverse_split') > 0
                  AND countif(source = 'massive' AND action_type = 'reverse_split') = 0
               ORDER BY y"""
        ).fetchall()
        checks.append(
            Check(
                "reverse split coverage",
                "warn" if gaps else "ok",
                "Alpaca reports reverse splits but Massive has only forward actions in "
                + ", ".join(str(year) for (year,) in gaps)
                if gaps
                else "no missing years detected where both sources report share changes",
            )
        )
    if {"returns", "daily_bars"} <= have:
        extra = _count(
            found,
            "SELECT count(*) FROM returns ANTI JOIN daily_bars USING (trade_date, symbol)",
        )
        lacking = _count(
            found,
            "SELECT count(*) FROM daily_bars ANTI JOIN returns USING (trade_date, symbol)",
        )
        checks.append(
            Check(
                "return rows",
                "fail" if extra or lacking else "ok",
                f"one row per daily bar: {extra:,} without a bar, {lacking:,} bars without one",
            )
        )
    if "security_events" in have:
        twice = _count(
            found,
            "SELECT count(*) FROM (SELECT security_id FROM security_events "
            f"WHERE event_type = '{DELISTING}' GROUP BY 1 HAVING count(*) > 1)",
        )
        checks.append(
            Check(
                "delistings",
                "fail" if twice else "ok",
                f"securities delisted twice: {twice:,}",
            )
        )
    if {"returns", "security_attributes"} <= have:
        holds = _HOLDS.format(symbol="r.symbol", day="r.trade_date")
        twice = _count(
            found,
            "SELECT count(*) FROM (SELECT a.security_id FROM returns r "
            f"JOIN security_attributes a ON {holds} WHERE r.delisting_return IS NOT NULL "
            "GROUP BY 1 HAVING count(*) > 1)",
        )
        loose = _count(
            found,
            "SELECT count(*) FROM returns r WHERE r.delisting_return IS NOT NULL AND NOT EXISTS "
            f"(SELECT 1 FROM security_attributes a WHERE {holds})",
        )
        checks.append(
            Check(
                "delisting returns",
                "fail" if twice or loose else "ok",
                f"securities with two: {twice:,}; on a bar no security holds: {loose:,}",
            )
        )
    if "securities" in have:
        unknown = {
            name: _count(
                found,
                f"SELECT count(*) FROM {name} WHERE security_id IS NOT NULL "
                "AND security_id NOT IN (SELECT security_id FROM securities)",
            )
            for name in (
                "security_attributes",
                "security_aliases",
                "security_events",
                "shares_outstanding",
            )
            if name in have
        }
        dangling = {name: n for name, n in unknown.items() if n}
        checks.append(
            Check(
                "security ids",
                "fail" if dangling else "ok",
                "every security_id is in securities"
                if not dangling
                else "not in securities: "
                + ", ".join(f"{name} {n:,}" for name, n in dangling.items()),
            )
        )
    return checks


def _summaries(groups: dict[str, list[dict]]) -> list[Check]:
    """The first grouping set covers the whole snapshot, independent of yearly counts."""
    checks = []
    if "delistings" in groups:
        r = groups["delistings"][0]
        checks.append(
            Check(
                "delisting share",
                "info",
                f"{r['events']:,} events ({r['securities']:,} securities), "
                f"{r['no_last_trade']:,} without a last trade, {r['with_last_trade']:,} with one "
                f"= {r['unestimated']:,} unestimated + {r['estimated']:,} estimated + "
                f"{r['missing']:,} missing ({r['unmarked']:,} without terminal record)",
            )
        )
    if "bars" in groups:
        r = groups["bars"][0]
        checks.append(
            Check(
                "bar identity",
                "info",
                f"{r['records']:,} rows, {r['securities']:,} resolved securities, "
                f"{r['unresolved']:,} unresolved rows ({r['unresolved_tickers']:,} tickers), "
                f"{r['other_listings']:,} WARRANT/UNIT/RIGHT/PFD rows",
            )
        )
    if "shares" in groups:
        r = groups["shares"][0]
        checks.append(
            Check(
                "shares tied",
                "info",
                f"{r['assigned']:,} of {r['records']:,} share counts tied to {r['securities']:,} securities, "
                f"{r['no_acceptance']:,} rows without acceptance time, "
                f"{r['unit_errors']:,} in the wrong unit, "
                f"{r['ads_ratio_unknown']:,} of depositary shares with no stated ratio",
            )
        )
    if "insiders" in groups:
        r = groups["insiders"][0]
        checks.append(
            Check(
                "insider as-of",
                "info",
                f"{r['no_filing']:,} of {r['filings']:,} accessions lack a matching filing, "
                f"{r['no_acceptance']:,} matched without acceptance time, "
                f"{r['hidden_records']:,} of {r['records']:,} lines invisible as of any time",
            )
        )
    return checks


def _review_checks(groups: dict, previous: dict | None) -> list[Check]:
    """Highlight new jumps and changes in daily coverage separately from bad keys."""
    checks = []
    for table in ("insider_owners", "insider_footnotes"):
        if table in groups:
            stats = groups[table][0]
            checks.append(
                Check(
                    f"{table} as-of",
                    "info",
                    f"{stats['hidden_records']:,} of {stats['records']:,} rows in {stats['hidden_filings']:,} filings lack verified acceptance",
                )
            )
    if "extreme_returns" in groups:
        rows = groups["extreme_returns"]
        counts = Counter(r["review"] for r in rows)
        detail = ", ".join(f"{key} {counts[key]:,}" for key in sorted(counts)) or "none"
        prior = (previous or {}).get("quality", {}).get("extreme_returns")
        if prior is not None:
            seen = {(x["symbol"], x["trade_date"]) for x in prior}
            added = sum((r["symbol"], r["trade_date"]) not in seen for r in rows)
            detail += f", {added:,} new since snapshot {previous['snapshot']}"
        checks.append(Check("tenfold review", "info", detail))
    days = groups.get("sessions", [])
    if len(days) == 21:
        today = days[0]
        changes = []
        for key in ("bars", "traded"):
            baseline = median(d[key] for d in days[1:])
            if baseline and abs(today[key] / baseline - 1) > 0.1:
                changes.append(f"{key} {today[key]:,} vs prior 20-session median {baseline:,.0f}")
        if changes:
            checks.append(
                Check(
                    "session coverage shift", "warn", today["session"] + ", " + ", ".join(changes)
                )
            )
    return checks


def _progress(lake: Lake, groups: dict) -> list[Check]:
    """Run outcome and the observed market and filing dates have different clocks."""
    from usequity.steps.sec import last_indexed

    notes = []
    successful = next(
        (r for r in reversed(health.runs(lake, last=100)) if r["status"] == "success"), None
    )
    if successful:
        notes.append(f"last successful run ended {successful['finished_at']}")
    if days := groups.get("sessions"):
        notes.append(f"latest bar session {days[0]['session']}")
    if lake.revisions("filings"):
        through = last_indexed(lake, include_facts=bool(lake.revisions("financial_facts")))
        notes.append(f"SEC indexed through {through or 'unknown'}")
    return [Check("data progress", "info", ", ".join(notes))] if notes else []


def _figures(found: Views) -> list[Check]:
    """How much of what the data model promises the stored rows give (§6 of the design)."""
    have = set(found.datasets)
    checks: list[Check] = []
    if {"securities", "security_events"} <= have:
        delisted, with_event = found.con.execute(
            "SELECT count(*), count(*) FILTER (WHERE EXISTS (SELECT 1 FROM security_events e "
            f"WHERE e.security_id = s.security_id AND e.event_type = '{DELISTING}')) "
            "FROM securities s WHERE NOT s.active"
        ).fetchall()[0]
        checks.append(
            Check(
                "delisted",
                "info",
                f"{with_event:,} of {delisted:,} inactive securities have a delisting event",
            )
        )
    if {"fundamentals", "filings"} <= have:
        hidden = _count(
            found,
            "SELECT count(*) FROM fundamentals d LEFT JOIN filings f USING(cik,accession) WHERE f.accepted_at IS NULL",
        )
        checks.append(
            Check(
                "fundamentals as-of",
                "warn" if hidden else "info",
                f"{hidden:,} vintages lack a verified acceptance time",
            )
        )
    for name in ("adj_factors", "returns"):
        if name not in have:
            continue
        counted = found.con.execute(
            f"SELECT flag, count(*) FROM (SELECT unnest(flags) AS flag FROM {name}) "
            "GROUP BY 1 ORDER BY 1"
        ).fetchall()
        detail = ", ".join(f"{flag} {n:,}" for flag, n in counted) or "none"
        if name == "returns":
            # A tenfold move no rule explains or marks: what the correction rules leave.
            left = _count(
                found,
                "SELECT count(*) FROM returns WHERE len(flags) = 0 AND retx IS NOT NULL "
                "AND (retx <= -0.9 OR retx >= 9)",
            )
            detail += f"; tenfold returns no flag explains: {left:,}"
        checks.append(Check(f"{name} flags", "info", detail))
    if "daily_bars" in have:
        bases = found.con.execute(
            "SELECT coalesce(close_basis, 'none'), count(*) FROM daily_bars GROUP BY 1 ORDER BY 2 DESC"
        ).fetchall()
        total = sum(n for _, n in bases) or 1
        checks.append(
            Check(
                "close basis",
                "info",
                ", ".join(f"{basis} {n / total:.1%}" for basis, n in bases) or "no bars",
            )
        )
    if {"insider_transactions", "filings"} <= have:
        read = (
            "SELECT accession FROM insider_owners"
            if "insider_owners" in have
            else "SELECT accession FROM insider_transactions"
        )
        leftover = _count(
            found,
            "SELECT count(*) FROM filings WHERE form IN ('3', '3/A', '4', '4/A', '5', '5/A') "
            "AND filed BETWEEN DATE '2003-06-30' AND DATE '2005-12-31' "
            f"AND primary_document LIKE '%.xml' AND accession NOT IN ({read})",
        )
        checks.append(
            Check(
                "insider 2003-05",
                "info",
                f"{leftover:,} ownership XML filings from 2003-06-30 to 2005-12-31 are not read",
            )
        )
        xml_left = _count(
            found,
            "SELECT count(*) FROM filings WHERE form IN ('3', '3/A', '4', '4/A', '5', '5/A') "
            "AND filed >= DATE '2006-01-01' AND primary_document LIKE '%.xml' "
            f"AND accession NOT IN ({read})",
        )
        checks.append(
            Check(
                "insider xml",
                "info",
                f"{xml_left:,} ownership XML filings since 2006 are not read yet",
            )
        )
    if "insider_footnotes" in have:
        notes = _count(found, "SELECT count(*) FROM insider_footnotes")
        checks.append(Check("insider footnotes", "info", f"{notes:,} footnote texts stored"))
    elif "insider_transactions" in have:
        checks.append(Check("insider footnotes", "info", "footnote texts are not stored yet"))
    if {"institutional_holdings", "security_cusips"} <= have:
        matched, total = found.con.execute(
            "SELECT coalesce(sum(h.value) FILTER (WHERE c.security_id IS NOT NULL), 0), "
            "coalesce(sum(h.value), 0) FROM institutional_holdings h "
            "LEFT JOIN security_cusips c USING (cusip) WHERE h.value > 0"
        ).fetchall()[0]
        share = (matched / total) if total else 0
        checks.append(
            Check(
                "13F cusip match",
                "info",
                f"{share:.1%} of 13F value joins a security through `security_cusips`",
            )
        )
        last = found.value("SELECT max(filed) FROM institutional_holdings")
        checks.append(Check("13F fill", "info", f"latest 13F filing stored: {last or 'none'}"))
    if "security_attributes" in have:
        crossed = _count(
            found,
            """
            WITH spans AS (
              SELECT security_id, symbol,
                     coalesce(start_date, DATE '1970-01-01') AS start_date,
                     end_date
              FROM security_attributes
            )
            SELECT count(*) FROM (
              SELECT DISTINCT
                least(a.security_id, c.security_id) AS left_id,
                greatest(a.security_id, c.security_id) AS right_id
              FROM spans a
              JOIN spans b
                ON b.security_id = a.security_id AND b.symbol <> a.symbol
               AND a.end_date IS NOT NULL
               AND b.start_date BETWEEN a.end_date + 1 AND a.end_date + 2
              JOIN spans c
                ON c.security_id <> a.security_id AND c.symbol = b.symbol
               AND c.end_date IS NOT NULL
               AND abs(c.end_date - a.end_date) <= 2
              JOIN spans d
                ON d.security_id = c.security_id AND d.symbol = a.symbol
               AND d.start_date BETWEEN c.end_date + 1 AND c.end_date + 2
            )
            """,
        )
        checks.append(
            Check(
                "ticker swaps",
                "info",
                f"{crossed:,} reciprocal same-day ticker swaps in identity intervals",
            )
        )
    return checks


def _coverage(lake: Lake, now: datetime | None) -> list[Check]:
    moment = now or datetime.now(UTC)
    found = health.coverage(lake, now=moment)
    if found is None:
        return [Check("coverage", "info", "no final session yet")]
    unsourced = access.unsourced(lake.root)
    gaps = {
        dataset: counts["gap"]
        for dataset, counts in found.counts().items()
        if counts["gap"] and dataset not in unsourced
    }
    idle = f"; no source for {', '.join(sorted(unsourced))}" if unsourced else ""
    if not gaps:
        return [Check("coverage", "ok", f"no owed cell is missing{idle}")]
    pending = sync_window.pending_periods(lake, found, gaps, moment)
    for dataset in pending:
        gaps[dataset] -= 1
        if not gaps[dataset]:
            del gaps[dataset]
    notes = []
    if gaps:
        detail = ", ".join(f"{dataset} {n:,}" for dataset, n in sorted(gaps.items()))
        notes.append(f"cells still owed: {detail}")
    if pending:
        detail = ", ".join(f"{name} {day}" for name, day in sorted(pending.items()))
        notes.append(f"awaiting sync (待同步): {detail}")
    return [Check("coverage", "warn" if gaps else "info", "; ".join(notes) + idle, pending)]


def verify(
    lake: Lake,
    *,
    snapshot: int | None = None,
    datasets: Sequence[str] | None = None,
    now: datetime | None = None,
) -> Verification:
    """Check *datasets* (all when ``None``) and the invariants between them at *snapshot*."""
    unknown = sorted(set(datasets or ()) - set(lake.registry.names()))
    if unknown:
        raise ValueError(f"no dataset {', '.join(unknown)}")
    whole = snapshot is None and datasets is None
    with views(lake, snapshot) as found:
        names = [name for name in found.datasets if datasets is None or name in datasets]
        tables = [_table(found, lake, name) for name in names]
        checks = [
            Check(name, "fail", reason)
            for name, reason in found.unreadable.items()
            if datasets is None or name in datasets
        ]
        for table in tables:
            problems = []
            if table.repeated:
                problems.append(f"{table.repeated:,} keys stored more than once")
            problems += [f"{n:,} rows refused by {rule}" for rule, n in table.refused.items()]
            checks.append(
                Check(table.dataset, "fail" if problems else "ok", "; ".join(problems) or "ok")
            )
        groups = {}
        if datasets is None:
            groups = quality.breakdown(found)
            groups.update(quality.review(found))
            prior = saved(lake.root) if whole else None
            if prior and (prior.get("snapshot") or 0) > (found.snapshot or 0):
                prior = None
            checks += _review_checks(groups, prior)
            checks += _invariants(found) + _figures(found) + _summaries(groups)
        at = found.snapshot
        for name in derivations.pending(lake, at):
            if datasets is None or name in datasets:
                checks.append(Check(f"{name} inputs", "fail", "pending rebuild: run `useq sync`"))
        rows = replay.inspect(lake, found) if whole and not found.unreadable else []
    if whole:
        checks += _progress(lake, groups)
        checks += _coverage(lake, now)
        checks += [Check("lost cells", "info", note) for note in health.loss_notes(lake)]
        if found.unreadable:
            checks.append(Check("replay", "warn", "skipped: unreadable datasets"))
        else:
            checks += [Check(*item) for item in replay.checks(rows)]
    findings = checked_findings(
        as_finding(check, dataset=check.name if check.name in lake.registry.names() else "lake")
        for check in checks
    )
    return Verification(
        at,
        tables,
        findings,
        breakdown=groups,
        replay=rows,
        current_snapshot=lake.snapshot() if whole else None,
    )


def freshness(checked: int | None, current: int | None) -> dict:
    """Compare snapshot identities again when serving a saved report."""
    gap = current - checked if checked is not None and current is not None else None
    return {"current_snapshot": current, "snapshot_gap": gap, "stale": gap != 0}


def save(found: Verification, root: Path) -> Path:
    """Keep *found* as the lake's latest whole-lake check (``logs/verify.json``)."""
    path = Path(root) / REPORT
    body = {
        "format": 2,
        "at": found.at.isoformat(),
        "snapshot": found.snapshot,
        "findings": found.findings,
        "quality": found.breakdown,
        "replay": found.replay,
        **freshness(found.snapshot, found.current_snapshot),
        "tables": [asdict(table) for table in found.tables],
    }
    return write_json_atomic(path, body, indent=1)


def saved(root: Path) -> dict | None:
    """The latest whole-lake check kept by `useq check`, or ``None``."""
    path = Path(root) / REPORT
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if body.get("format") == 2 and isinstance(body.get("findings"), list):
        return body
    if body.get("format") == 1 and isinstance(body.get("checks"), list):
        # An older report still names checks; present it as findings until the next check.
        body = {
            **body,
            "format": 2,
            "findings": checked_findings(
                as_finding(Check(item["name"], item["state"], item["detail"]))
                for item in body["checks"]
            ),
        }
        return body
    return None
