"""Checks a lake's stored rows at one snapshot, for `usequity check`.

Each dataset: its rows, a digest of them, keys stored twice, and rows its
rules refuse now (a rule added after they were written). Across datasets: the
invariants the derived tables promise each other. With the latest snapshot,
also the cells the coverage ledger still owes, and the last sessions' kept
answers replayed against the rows published from them (:mod:`usequity.replay`).
Read-only: nothing is fetched or written.

A digest is the sum of a hash of every row, so it does not depend on row
order; two lakes or two snapshots with the same digest hold the same rows.
It is DuckDB's hash, so compare digests made by the same DuckDB version.
"""

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from equitylake_core.catalog import quote_identifier
from equitylake_core.lake import Lake

from usequity import access, health, replay
from usequity.datasets.security_events.spec import DELISTING
from usequity.sql import Views, views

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
    checks: list[Check]
    at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @property
    def failed(self) -> list[str]:
        return [check.name for check in self.checks if check.state == "fail"]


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
    if {"security_events", "returns", "security_attributes"} <= have:
        holds = _HOLDS.format(symbol="r.symbol", day="r.trade_date")
        events, with_return = found.con.execute(
            "SELECT count(*), count(*) FILTER (WHERE EXISTS (SELECT 1 FROM returns r "
            f"JOIN security_attributes a ON {holds} WHERE a.security_id = e.security_id "
            "AND r.delisting_return IS NOT NULL)) "
            f"FROM security_events e WHERE e.event_type = '{DELISTING}'"
        ).fetchall()[0]
        checks.append(
            Check(
                "delisting share",
                "info",
                f"{with_return:,} of {events:,} delisting events have a delisting return",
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
    return checks


def _coverage(lake: Lake, now: datetime | None) -> list[Check]:
    found = health.coverage(lake, now=now)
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
    detail = ", ".join(f"{dataset} {n:,}" for dataset, n in sorted(gaps.items())) + idle
    # Today's session is owed from its settle time until the next scheduled
    # update, so a gap is a warning: `usequity sync` is what fills it.
    return [Check("coverage", "warn", f"cells still owed: {detail}")]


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
        if datasets is None:
            checks += _invariants(found) + _figures(found)
        at = found.snapshot
    if snapshot is None and datasets is None:
        checks += _coverage(lake, now)
        checks += [Check(*found) for found in replay.replay(lake)]
    return Verification(at, tables, checks)


def save(found: Verification, root: Path) -> Path:
    """Keep *found* as the lake's latest whole-lake check (``logs/verify.json``)."""
    path = Path(root) / REPORT
    path.parent.mkdir(parents=True, exist_ok=True)
    body = {
        "format": 1,
        "at": found.at.isoformat(),
        "snapshot": found.snapshot,
        "checks": [asdict(check) for check in found.checks],
        "tables": [asdict(table) for table in found.tables],
    }
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(body, indent=1), encoding="utf-8")
    os.replace(temp, path)
    return path


def saved(root: Path) -> dict | None:
    """The latest whole-lake check kept by `usequity check`, or ``None``."""
    path = Path(root) / REPORT
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return body if body.get("format") == 1 else None
