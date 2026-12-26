"""Public FINRA Daily List and OTC Reporting Facility files for local review.

The two feeds answer different questions. A deletion can identify the final
event. An ORF volume is evidence of trading only. Neither implies a payoff.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime

import polars as pl
from equitylake_core.source import Request, gather

from usequity.datasets.short_volume import finra as volume
from usequity.sources.finra import NAME

API = "https://api.finra.org/data/group/otcMarket/name/otcDailyList"
ARCHIVES = "https://otce.finra.org/otce/assets/archives/otcDailyList/"
PAGE = 500


@dataclass(frozen=True)
class Notice:
    reference: str
    announced: datetime
    effective: date | None
    symbol: str
    successor: str
    reason: str
    name: str
    comment: str
    cash: str
    revision: date
    distribution: str = ""
    action: str = ""
    payment: date | None = None
    reverse: str = ""
    forward: str = ""

    @property
    def move(self) -> bool:
        return self.reason.startswith("Market Center Change Delisted from ")


def page_request(symbols: list[str], field: str, offset: int) -> Request:
    if field not in ("oldSymbolCode", "newSymbolCode") or not symbols or offset < 0:
        raise ValueError("Invalid Daily List query")
    body = json.dumps(
        {
            "domainFilters": [{"fieldName": field, "values": sorted(set(symbols))}],
            "offset": offset,
            "limit": PAGE,
        },
        sort_keys=True,
    ).encode()
    return Request(NAME, "otc/daily-list/" + hashlib.sha256(body).hexdigest(), API, body=body)


def parse_page(body: bytes) -> list[Notice]:
    data = json.loads(body)
    if not isinstance(data, list):
        raise ValueError("Expected a Daily List page")
    return [
        Notice(
            str(r["OTCDailyListID"]),
            datetime.fromisoformat(r["dailyListDatetime"]),
            date.fromisoformat(r["exDate"][:10]) if r.get("exDate") else None,
            r["oldSymbolCode"] or "",
            r["newSymbolCode"] or "",
            r["dailyListReasonDescription"] or "",
            r["oldSecurityDescription"] or "",
            r["commentText"] or "",
            str(r["cashAmountText"] or ""),
            date.fromisoformat(r["calendarDay"]),
            str(r.get("dividendMasterID") or ""),
            r.get("dailyListEventCode") or "",
            date.fromisoformat(r["paymentDate"][:10]) if r.get("paymentDate") else None,
            r.get("reverseSplitRate") or "",
            r.get("forwardSplitRate") or "",
        )
        for r in data
    ]


def latest(rows: Iterable[Notice]) -> list[Notice]:
    """The same Daily List ID can be revised on another partition day."""
    by_id: dict[str, Notice] = {}
    for row in rows:
        old = by_id.get(row.reference)
        if old is None or (row.revision, row.announced) > (old.revision, old.announced):
            by_id[row.reference] = row
        elif (row.revision, row.announced) == (old.revision, old.announced) and old != row:
            raise ValueError(f"Conflicting Daily List notice {row.reference}")
    return sorted(by_id.values(), key=lambda x: (x.announced, x.reference))


def current_distributions(rows: Iterable[Notice]) -> dict[str, Notice]:
    """FINRA sometimes assigns a new list ID to each change or cancellation."""
    groups = {}
    for event in latest(rows):
        if not event.distribution:
            continue
        key = event.distribution
        old = groups.get(key)
        if old is not None and old.announced == event.announced:
            raise ValueError(f"Ambiguous distribution revisions for {key}")
        groups[key] = event
    return groups


def holding_path(move: Notice, rows: Iterable[Notice]) -> list[Notice]:
    """Trace dated ticker changes from a verified transfer, for manual review.

    Supply both sides of each change. A later bankruptcy can be years away.
    Stop at a new listing or a terminal deletion to avoid following a reused
    symbol. A path identifies candidate notices, never an economic outcome.
    """
    if not move.move or not move.effective:
        raise ValueError("Expected a dated market transfer")
    return _path(move, _timeline(rows))


def _timeline(rows: Iterable[Notice]) -> list[Notice]:
    notices = latest(rows)
    current = current_distributions(notices)
    dated = [
        n
        for n in notices
        if n.effective and n.action != "DD" and (not n.distribution or current[n.distribution] == n)
    ]
    return sorted(dated, key=lambda n: (n.effective, n.announced))


def redemption(event: Notice) -> bool:
    """Candidate deletions only. A distribution amount still needs independent review."""
    return event.action == "SD" and (
        event.reason == "Redemption"
        or (event.reason == "Other" and event.comment.startswith("Liquidation."))
    )


def _path(move: Notice, dated: list[Notice]) -> list[Notice]:
    symbol = move.symbol
    path = []
    for event in dated:
        if event.effective < move.effective:
            continue
        if event.symbol != symbol or event.reference == move.reference:
            continue
        if event.move:
            if event.effective > move.effective or event.name != move.name:
                break
            continue
        if event.successor and event.successor != symbol:
            path.append(event)
            symbol = event.successor
        elif not event.successor and (
            redemption(event)
            or event.reason.startswith(
                (
                    "Bankruptcy Plan Effective",
                    "Acquisition/Merger",
                    "Charter Cancelled",
                    "Company Going Private",
                    "Liquidation/Final Distribution",
                )
            )
        ):
            path.append(event)
            break
    return path


@dataclass(frozen=True)
class _DailyPage:
    """Keep earlier pages when FINRA returns HTTP 204 at the next offset."""

    request: Request

    def plan(self, gaps):
        return [self.request]

    def parse(self, request, body):
        return pl.DataFrame(parse_page(body))


def notices(fetcher, symbols: Iterable[str]) -> list[Notice]:
    """Read both sides of changes. FINRA uses the old symbol even for additions."""
    wanted = sorted(set(symbols))
    out = []
    for field in ("oldSymbolCode", "newSymbolCode"):
        for i in range(0, len(wanted), 50):
            group = wanted[i : i + 50]
            offset = 0
            seen = set()
            while True:
                source = _DailyPage(page_request(group, field, offset))
                batch = gather(fetcher, source, pl.DataFrame())
                if batch.failed:
                    if batch.failed[0].status == 204:
                        break
                    raise batch.failed[0]
                page = [Notice(**row) for row in batch.rows.iter_rows(named=True)]
                if not page:
                    break
                for item in page:
                    symbol = item.symbol if field == "oldSymbolCode" else item.successor
                    if symbol not in group or item in seen:
                        raise ValueError("Unfiltered or repeated Daily List page")
                    seen.add(item)
                out.extend(page)
                if len(page) < PAGE:
                    break
                offset += len(page)
    return latest(out)


def follow_notices(fetcher, moves: Iterable[Notice]) -> list[Notice]:
    """Refresh both sides of each transfer and follow previously unseen tickers.

    Only dated, reachable changes extend the search. Revisited symbols need
    no further requests. A missing or changed seed invalidates the review.
    """
    starts = list(moves)
    if any(not m.move or not m.effective for m in starts):
        raise ValueError("Expected dated market transfers")
    pending = {m.symbol for m in starts}
    covered: set[str] = set()
    rows: list[Notice] = []
    while pending:
        rows = latest([*rows, *notices(fetcher, pending)])
        covered.update(pending)
        by_id = {n.reference: n for n in rows}
        if any(by_id.get(m.reference) != m for m in starts):
            raise ValueError("Missing or revised market transfer")
        timeline = _timeline(rows)
        pending = {
            event.successor
            for move in starts
            for event in _path(move, timeline)
            if event.successor and event.successor not in covered
        }
    return rows


def archive_request(day: date) -> Request:
    return Request(NAME, f"otc/archive/{day}", ARCHIVES + f"DL_{day:%m%d%Y}.txt")


def parse_archive(body: bytes) -> list[Notice]:
    """Parse 2016–18 text files. A comment may contain a line break."""
    try:
        text = body.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = body.decode("cp1252", "replace")
    chunks = re.split(r"\r?\n(?=\d{2}-[a-zA-Z]{3}-\d{4} )", text.strip())
    if not chunks[0].startswith("Daily List Date|Type|New Symbol|Old Symbol|") or "\n" in chunks[0]:
        raise ValueError("Invalid Daily List archive header")
    rows = []
    for n, chunk in enumerate(chunks[1:], 2):
        fields = " ".join(chunk.splitlines()).split("|")
        if len(fields) < 31:
            raise ValueError(f"Incomplete Daily List record {n}")
        when = datetime.strptime(fields[0], "%d-%b-%Y %H:%M:%S")
        day = datetime.strptime(fields[6], "%d-%b-%y").date() if fields[6] else None
        rows.append(
            Notice(
                f"DL_{when:%m%d%Y}-{n}",
                when,
                day,
                fields[3],
                fields[2],
                fields[1],
                fields[5],
                fields[7],
                fields[30],
                when.date(),
            )
        )
    return rows


def orf_request(day: date) -> Request:
    return volume.day_request(day, "FORF")


def traded_volume(body: bytes, day: date, symbol: str) -> int | None:
    """Check a single candidate without mixing OTC activity into NMS volumes."""
    rows = volume.parse_short_volume(body)
    if rows.is_empty() or set(rows["trade_date"]) != {day} or set(rows["markets"]) != {"O"}:
        raise ValueError("Unexpected OTC volume file")
    found = rows.filter(symbol=symbol)["total_volume"]
    if len(found) > 1:
        raise ValueError("Ambiguous OTC volume")
    return int(found.item()) if len(found) and found.item() > 0 else None
