"""`useq serve`: the core's read-only console, with what this market adds.

The datasets are grouped as the update builds them; coverage is the same plan
`useq status` reports; the check report is the last whole-lake
`useq check`; runs come from the lake's run table.
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

from equitylake_core.app.serve import Check, Console, Report
from equitylake_core.app.serve import serve as serve_console

from usequity import health, open_lake, verify

GROUPS = {
    "calendar and identity": (
        "trading_calendar",
        "securities",
        "security_attributes",
        "security_aliases",
        "security_events",
    ),
    "prices and actions": (
        "daily_bars",
        "official_closes",
        "corporate_actions",
        "adj_factors",
        "returns",
    ),
    "rates": ("treasury_rates",),
    "short selling": ("short_volume", "short_interest", "fails_to_deliver"),
    "SEC": (
        "issuers",
        "industry_classification",
        "filings",
        "filing_events",
        "earnings_announcements",
        "financial_facts",
        "fundamentals",
        "cover_pages",
        "shares_outstanding",
        "insider_transactions",
        "insider_owners",
        "insider_footnotes",
        "institutional_holdings",
        "institutional_reports",
        "security_cusips",
    ),
}
#: Where coverage starts, so where the heatmap starts.
SINCE = date(2016, 1, 1)


def report(root: Path, *, lake=None) -> Report | None:
    """The last whole-lake `useq check`, as the console shows it."""
    body = verify.saved(root)
    losses = health.loss_notes(lake) if lake is not None else []
    if body is None and not losses:
        return None
    if body is None:
        body = {"findings": []}
    at = datetime.fromisoformat(body["at"]) if body.get("at") else None
    status = []
    if lake is not None:
        current = lake.snapshot()
        checked = body.get("snapshot")
        gap = verify.freshness(checked, current)["snapshot_gap"]
        if gap is None or at is None:
            status.append(
                Check("last check", "warn", f"no dated snapshot report; current {current}")
            )
        else:
            state = "stale" if gap else "current"
            status.append(
                Check(
                    "last check",
                    "warn" if gap else "ok",
                    f"{state}: {at.isoformat()}, checked snapshot {checked}, current {current}, gap {gap}",
                )
            )
    return Report(
        checks=status
        + [
            Check(item.name, item.state, item.detail)
            for item in (verify.as_check(finding) for finding in body["findings"])
            if lake is None or item.name != "lost cells"
        ]
        + [Check("lost cells", "info", note) for note in losses],
        at=at,
        snapshot=body.get("snapshot"),
        command="useq check",
    )


def build(root: str | Path | None = None) -> Console:
    lake = open_lake(root)
    where = Path(lake.root)
    return Console(
        lake=lake,
        title="USEquity",
        market="US equities",
        groups=GROUPS,
        coverage=lambda: health.coverage(lake),
        report=lambda: report(where, lake=lake),
        journal=health.journal(where),
        example="AAPL, META",
        since=SINCE,
    )


def serve(
    root: str | Path | None = None,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    open_browser: bool = False,
) -> None:
    serve_console(build(root), host=host, port=port, open_browser=open_browser)
