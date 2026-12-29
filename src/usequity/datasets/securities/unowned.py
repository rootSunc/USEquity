"""Who held a ticker on the days no interval covers.

A name change that gives a ticker to someone starts their interval that day.
The bars before it are another holder's, or the same security's under a
ticker the sources date wrongly, and no source of :mod:`.build` says whose.
Two others do, both dated: the reference list as of a past day, and the
CUSIPs of SEC's fails-to-deliver files. This gives each such stretch to

1. the security with the share-class FIGI the directory gave the ticker then;
2. else the one whose own days show the CUSIP the ticker had then;
3. else, where no FIGI is known, the same issuer's security that first trades
   within days of the stretch's end, near its price: a ticker change no source
   reported;
4. else a security of its own, described as the directory or SEC did then.

A stretch nothing describes stays without a security. So does one whose
security was trading under another ticker, unless the directory says that
ticker was another class: then the other ticker is what moves.
"""

from __future__ import annotations

from bisect import bisect_left
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta

import polars as pl

from usequity.datasets.securities import ids, types
from usequity.datasets.securities.ciks import words
from usequity.datasets.securities.vendors.openfigi import same_name

DAY = timedelta(days=1)
NEVER = date.max
#: A ticker silent for longer can have changed hands: each side needs its own evidence.
SILENCE = timedelta(days=10)
#: A silent span with no evidence joins a neighbour this near, at a price this close.
NEAR = timedelta(days=180)
RATIO = 1.5
#: A new ticker's first bar this soon after the old one's last is a ticker change.
CHANGE = timedelta(days=7)
#: Fails settle days after the trade: a new holder's first days still show the old CUSIP.
SETTLES = timedelta(days=7)
#: A source dates a ticker change at most this late.
LATE = timedelta(days=60)
#: Lines of an issuer that trade beside its shares: a change of ticker keeps the kind.
BESIDE = ("WARRANT", "RIGHT", "UNIT", "PFD", "BOND", "SP")
#: Fewer sessions than this do not make a security of their own.
SESSIONS = 5

#: ``symbol``, ``cusip``, ``settlement_date``, ``description`` of fails to deliver.
FAILS_SCHEMA = {
    "symbol": pl.String,
    "cusip": pl.String,
    "settlement_date": pl.Date,
    "description": pl.String,
}


@dataclass(frozen=True)
class Evidence:
    """What the lake says of tickers, asked for only the tickers in question."""

    #: The days with volume that no interval of the given ``security_attributes``
    #: rows covers: ``symbol``, ``trade_date``, ``close``.
    unowned: Callable[[pl.DataFrame], pl.DataFrame]
    #: Bars with volume of some tickers: ``symbol``, ``trade_date``, ``close``.
    bars: Callable[[Iterable[str]], pl.DataFrame]
    #: Every fail (:data:`FAILS_SCHEMA`) of the CUSIPs seen under some tickers.
    fails: Callable[[Iterable[str]], pl.DataFrame]
    #: The names, present and former, of a registrant.
    names: Callable[[str | None], list[str]] = lambda _cik: []


@dataclass
class _Stretch:
    symbol: str
    days: list[date]
    opened: float
    closed: float
    records: list[tuple[date, dict]] = field(default_factory=list)
    cusips: Counter = field(default_factory=Counter)
    descriptions: list[str] = field(default_factory=list)

    @property
    def first(self) -> date:
        return self.days[0]

    @property
    def last(self) -> date:
        return self.days[-1]

    def said(self, key: str) -> list[str]:
        """What the directory said of the ticker, the latest last."""
        return [row[key] for _, row in self.records if row.get(key)]

    @property
    def silent(self) -> bool:
        return not self.records and not self.cusips

    def same(self, other: _Stretch) -> bool:
        if set(self.cusips) & set(other.cusips):
            return True
        apart = 0
        for key in ("share_class_figi", "cik"):
            here, there = set(self.said(key)), set(other.said(key))
            if here & there:
                return True
            apart += bool(here and there)
        if apart == 2:  # two companies of one name: II-VI took Coherent's
            return False
        mine, theirs = self.said("name"), other.said("name")
        return bool(mine and theirs) and (
            same_name(mine[-1], theirs[0]) and same_name(theirs[0], mine[-1])
        )

    def near(self, other: _Stretch) -> bool:
        first, second = sorted((self, other), key=lambda item: item.first)
        return second.first - first.last <= NEAR and _close(first.closed, second.opened)

    def join(self, other: _Stretch) -> _Stretch:
        first, second = sorted((self, other), key=lambda item: item.first)
        return _Stretch(
            self.symbol,
            [*first.days, *second.days],
            first.opened,
            second.closed,
            [*first.records, *second.records],
            first.cusips + second.cusips,
            [*first.descriptions, *second.descriptions],
        )


def _close(one: float, other: float) -> bool:
    low, high = sorted((one, other))
    return low > 0 and high / low <= RATIO


def plain(symbol: str) -> str:
    """A ticker as SEC's files spell it: ``CLA.U`` is ``CLAU``."""
    return symbol.replace(".", "")


def _covers(row: dict, day: date) -> bool:
    return (row["start_date"] or date.min) <= day <= (row["end_date"] or NEVER)


def _overlaps(row: dict, first: date, last: date) -> bool:
    return (row["start_date"] or date.min) <= last and (row["end_date"] or NEVER) >= first


def _stretches(days: pl.DataFrame, rows: list[dict], listings: dict, fails: dict) -> list[_Stretch]:
    """The days no one holds, cut where another held the ticker or it changed hands."""
    owned = defaultdict(list)
    for row in rows:
        if row["line"] == "regular":
            owned[row["symbol"]].append(row)
    found: list[_Stretch] = []
    for (symbol,), frame in days.sort("symbol", "trade_date").group_by(
        "symbol", maintain_order=True
    ):
        parts: list[list[_Stretch]] = [[]]
        previous = None
        for day, close in frame.select("trade_date", "close").iter_rows():
            held = previous is not None and any(
                _overlaps(row, previous, day) for row in owned[symbol]
            )
            if held:
                parts.append([])
            if previous is None or held or day - previous > SILENCE:
                parts[-1].append(_Stretch(symbol, [day], close, close))
            else:
                parts[-1][-1].days.append(day)
                parts[-1][-1].closed = close
            previous = day
        for part in parts:
            for item in part:
                item.records = [
                    (day, row)
                    for day, row in listings.get(symbol, ())
                    if item.first <= day <= item.last
                ]
                for day, cusip, description in fails.get(plain(symbol), ()):
                    if item.first <= day <= item.last:
                        item.cusips[cusip] += 1
                        if description:
                            item.descriptions.append(description)
            found.extend(_joined(part))
    return found


def _joined(part: list[_Stretch]) -> list[_Stretch]:
    """*part* with the spans of one holder joined across its silences."""
    known: list[_Stretch] = []
    for item in part:
        if known and not item.silent and not known[-1].silent and known[-1].same(item):
            known[-1] = known[-1].join(item)
        elif known and (item.silent or known[-1].silent) and known[-1].near(item):
            known[-1] = known[-1].join(item)
        else:
            known.append(item)
    # A silent span between can have hidden that both sides are the same.
    out: list[_Stretch] = []
    for item in known:
        if out and not item.silent and not out[-1].silent and out[-1].same(item):
            out[-1] = out[-1].join(item)
        else:
            out.append(item)
    return out


class _Lines:
    """The rows of ``security_attributes`` while stretches are given to securities."""

    def __init__(self, index: dict[str, dict], rows: list[dict], evidence: Evidence):
        self.index, self.rows, self.evidence = index, rows, evidence
        self.days: dict[str, list[date]] = {}
        self.closes: dict[str, list[float]] = {}

    def of(self, security_id: str) -> list[dict]:
        return [r for r in self.rows if r["security_id"] == security_id and r["line"] == "regular"]

    def load(self, symbols: Iterable[str]) -> None:
        asked = sorted(set(symbols) - set(self.days))
        if not asked:
            return
        for symbol in asked:
            self.days[symbol], self.closes[symbol] = [], []
        bars = self.evidence.bars(asked).select("symbol", "trade_date", "close")
        for symbol, day, close in bars.sort("symbol", "trade_date").iter_rows():
            self.days[symbol].append(day)
            self.closes[symbol].append(close)

    def next(self, symbol: str, first: date) -> tuple[date, float] | None:
        """The ticker's first bar with volume on or after a day."""
        self.load([symbol])
        at = bisect_left(self.days[symbol], first)
        if at == len(self.days[symbol]):
            return None
        return self.days[symbol][at], self.closes[symbol][at]

    def traded(self, symbol: str, first: date, last: date) -> bool:
        found = self.next(symbol, first)
        return found is not None and found[0] <= last


def assign(
    index: dict[str, dict],
    rows: list[dict],
    *,
    listings: dict[str, list[tuple[date, dict]]],
    evidence: Evidence,
    schema: dict,
    since: date | None,
) -> dict[str, int]:
    """Give the days no interval covers to the security that traded, in *index* and *rows*.

    *since* is the lake's first session: a ticker trading by then has a start
    no source knows. Returns how many stretches each way of 1 to 4 explained,
    and how many are ``unknown`` or ``beside`` another ticker of the security.
    """
    days = evidence.unowned(pl.DataFrame(rows, schema=schema))
    lines = _Lines(index, rows, evidence)
    counts: Counter = Counter({"unnamed": _unnamed(lines, listings, since)})
    if days.is_empty():
        return counts
    fails = _fails(evidence, days["symbol"].unique())
    stretches = _stretches(days, rows, listings, fails)
    classes = _classes(index, rows, listings)
    holders = _holders(rows, fails)
    for item in sorted(stretches, key=lambda one: (one.first, one.symbol)):
        figis, registrants = set(item.said("share_class_figi")), set(item.said("cik"))
        if item.silent:
            counts["unknown"] += 1
            continue
        if len(figis) > 1 and len(registrants) > 1:
            counts["unknown"] += 1  # two companies, and no day that parts them
            continue
        figi = item.said("share_class_figi")[-1] if figis else None
        if figi is not None and not (ids.is_figi(figi) and len(figi) == 12):
            figi = None
        owner = how = None
        if figi is not None:
            owner, how = (figi if figi in index else classes.get(figi)), "figi"
        if owner is None or owner not in index:
            owner, how = _by_cusip(item, holders, index), "cusip"
        if owner is None and figi is None:
            owner, how = _same_ticker(item, lines, holders), "same_ticker"
        if owner is None and figi is None:
            owner, how = _successor(item, lines), "successor"
        if owner is None:
            if len(item.days) < SESSIONS:
                counts["unknown"] += 1
                continue
            _found(item, figi, lines, schema, since)
            counts["new"] += 1
            continue
        if not _make_room(item, owner, lines, listings, schema):
            counts["beside"] += 1
            continue
        _give(item, owner, lines, since)
        counts[how] += 1
    return counts


def _unnamed(lines: _Lines, listings: dict, since: date | None) -> int:
    """Join a holder no record names to the security whose FIGI the directory gave it.

    Where the ticker's later record starts too late, the build invents an
    earlier holder for the days before. All its tickers move, or none. A class
    can change its FIGI (Granite's units, GRP.U): then the last one counts, if
    one registrant had the ticker all along and the FIGI's owner has it from the
    next day.
    """
    joined = 0
    stated = {
        record["share_class_figi"]: key
        for key, record in lines.index.items()
        if record.get("share_class_figi")
    } | {key: key for key in lines.index}
    held = defaultdict(list)
    for row in lines.rows:
        record = lines.index[row["security_id"]]
        if not record.get("name") and not record.get("share_class_figi"):
            held[row["security_id"]].append(row)
    for key, own in sorted(held.items()):
        regular = [row for row in own if row["line"] == "regular"]
        figis = set().union(*(_classed(row, listings) for row in regular))
        if len(figis) > 1:
            figis = _passed_on(regular, lines, listings, stated)
        owner = stated.get(next(iter(figis))) if len(figis) == 1 else None
        if owner is None or owner == key:
            continue
        items, idle = [], []
        for row in regular:
            lines.load([row["symbol"]])
            days = [day for day in lines.days[row["symbol"]] if _covers(row, day)]
            if days:
                records = [x for x in listings.get(row["symbol"], ()) if _covers(row, x[0])]
                items.append(_Stretch(row["symbol"], days, 0.0, 0.0, records))
            else:
                idle.append(row)
        if any(
            _overlaps(other, item.first, item.last)
            and lines.traded(
                other["symbol"],
                max(other["start_date"] or date.min, item.first),
                min(other["end_date"] or NEVER, item.last),
            )
            for item in items
            for other in lines.of(owner)
        ):
            continue
        for row in own:
            if row["line"] == "regular":
                lines.rows.remove(row)
            else:
                row["security_id"] = owner
        for row in idle:
            _follow(row, owner, lines)
        for item in sorted(items, key=lambda one: one.first):
            for other in lines.of(owner):
                if _overlaps(other, item.first, item.last):
                    _cut(other, item, lines)
            _give(item, owner, lines, since)
        del lines.index[key]
        joined += 1
    return joined


def _passed_on(
    regular: list[dict], lines: _Lines, listings: dict, stated: dict[str, str]
) -> set[str]:
    """The last FIGI of a holder's only described ticker, where its owner has the ticker next."""
    described = [row for row in regular if _classed(row, listings)]
    if len(described) != 1 or described[0]["end_date"] is None:
        return set()
    row = described[0]
    records = [record for day, record in listings[row["symbol"]] if _covers(row, day)]
    figi = records[-1].get("share_class_figi")
    follows = any(
        other["symbol"] == row["symbol"] and other["start_date"] == row["end_date"] + DAY
        for other in lines.of(stated.get(figi, ""))
    )
    one = len({record.get("cik") for record in records}) == 1 and records[-1].get("cik")
    return {figi} if follows and one else set()


def _follow(row: dict, owner: str, lines: _Lines) -> None:
    """Keep a stated ticker with no bars (``NOVAQ`` after ``NOVA``) where *owner* has none either.

    A change reported before the old ticker stopped (``GREXF`` three weeks
    early) starts the day after the old one ended.
    """
    start, end = row["start_date"], row["end_date"]
    beside = [r for r in lines.of(owner) if _overlaps(r, start or date.min, end or NEVER)]
    if start is None:
        return
    if len(beside) == 1 and end is None and _early(row, beside[0], lines):
        old = beside[0]
        old["status"] = "renamed"
        row.update(security_id=owner, start_date=old["end_date"] + DAY)
        lines.rows.append(row)
        lines.index[owner].update(symbol=row["symbol"], delist_date=None)
        return
    if any(
        (r["start_date"] or date.min) < start
        or lines.traded(r["symbol"], r["start_date"] or date.min, r["end_date"] or NEVER)
        for r in beside
    ):
        return
    for other in beside:
        lines.rows.remove(other)
    row["security_id"] = owner
    lines.rows.append(row)
    if row["end_date"] is None:
        lines.index[owner]["symbol"] = row["symbol"]


def _early(row: dict, old: dict, lines: _Lines) -> bool:
    """Whether *old*, the ticker's last days before *row*, begins with the change and soon ends."""
    return (
        old["start_date"] == row["start_date"]
        and old["end_date"] is not None
        and old["end_date"] - old["start_date"] <= LATE
        and not lines.index[old["security_id"]].get("active")
        and lines.traded(old["symbol"], old["start_date"], old["end_date"])
        and not lines.traded(row["symbol"], old["start_date"], old["end_date"])
    )


def _fails(evidence: Evidence, symbols: Iterable[str]) -> dict[str, list[tuple[date, str, str]]]:
    found = defaultdict(list)
    asked = sorted({plain(symbol) for symbol in symbols})
    for symbol, cusip, day, description in (
        evidence.fails(asked).select(list(FAILS_SCHEMA)).sort("settlement_date").iter_rows()
    ):
        found[symbol].append((day, cusip, description))
    return found


def _classes(index: dict, rows: list[dict], listings: dict) -> dict[str, str]:
    """The security each share-class FIGI is, where the security's own record has none.

    A FIGI its record states comes first; else the one security whose own days
    the directory gave that FIGI, as long as its record states no other.
    """
    stated = {
        record["share_class_figi"]: key
        for key, record in index.items()
        if record.get("share_class_figi")
    } | {key: key for key in index}
    dated = defaultdict(set)
    for row in rows:
        if row["line"] != "regular" or index[row["security_id"]].get("share_class_figi"):
            continue
        for day, record in listings.get(row["symbol"], ()):
            if record.get("share_class_figi") and _covers(row, day):
                dated[record["share_class_figi"]].add(row["security_id"])
    alone = {figi: next(iter(found)) for figi, found in dated.items() if len(found) == 1}
    return alone | stated


def _holders(rows: list[dict], fails: dict) -> dict[str, Counter]:
    """The securities each CUSIP failed under, on their own days."""
    found: dict[str, Counter] = defaultdict(Counter)
    for row in rows:
        if row["line"] == "regular":
            start = row["start_date"]
            for day, cusip, _ in fails.get(plain(row["symbol"]), ()):
                if _covers(row, day) and (start is None or day >= start + SETTLES):
                    found[cusip][row["security_id"]] += 1
    return found


def _by_cusip(item: _Stretch, holders: dict[str, Counter], index: dict) -> str | None:
    """The one security that has the stretch's last CUSIP on most of its other days."""
    for cusip, _ in item.cusips.most_common(3):
        found = holders.get(cusip)
        if not found:
            continue
        (owner, count), total = found.most_common(1)[0], sum(found.values())
        if count >= 2 and count / total >= 0.8 and owner in index:
            return owner
    return None


def _same_ticker(item: _Stretch, lines: _Lines, holders: dict[str, Counter]) -> str | None:
    """The ticker's next or previous holder, where that is the same security.

    Its CUSIPs there are the same issuer's (a reverse split changes the rest),
    or its ticker change is dated late: the ticker first traded in the weeks
    before, near the same price, and its former ticker had stopped.
    """
    own = [
        r
        for r in lines.rows
        if r["line"] == "regular" and r["symbol"] == item.symbol and r["start_date"] is not None
    ]
    after = min(
        (r for r in own if r["start_date"] > item.last), key=lambda r: r["start_date"], default=None
    )
    before = max(
        (r for r in own if r["end_date"] and r["end_date"] < item.first),
        key=lambda r: r["end_date"],
        default=None,
    )
    issuers = {cusip[:6] for cusip in item.cusips}
    for row in (after, before):
        if row is not None and any(
            row["security_id"] in found and cusip[:6] in issuers for cusip, found in holders.items()
        ):
            return row["security_id"]
    if after is None or after["start_date"] - item.first > LATE:
        return None
    follows = lines.next(item.symbol, after["start_date"])
    if (
        follows is None
        or follows[0] - item.last > SILENCE
        or lines.traded(item.symbol, item.first - NEAR, item.first - DAY)
        or not _close(follows[1], item.closed)
    ):
        return None
    return after["security_id"]


def _successor(item: _Stretch, lines: _Lines) -> str | None:
    """The same issuer's security whose first bar follows the stretch's last within days.

    A price far off is a reverse merger or a consolidation no action of the
    lake explains: one security would show a return nobody had (MYND to EMMA).
    """
    found = []
    registrants = set(item.said("cik"))
    names = item.said("name")[-1:]
    kind = (item.said("type") or [None])[-1]
    for row in lines.rows:
        start = row["start_date"]
        if (
            row["line"] != "regular"
            or row["start_basis"] != "first_bar"
            or start is None
            or not item.last < start <= item.last + CHANGE
            or row["symbol"] == item.symbol
        ):
            continue
        owner = row["security_id"]
        record = lines.index[owner]
        if record["asset_type"] != kind and {record["asset_type"], kind} & set(BESIDE):
            continue
        known = [record.get("name"), *lines.evidence.names(record.get("cik"))]
        if not (record.get("cik") and record["cik"] in registrants) and not any(
            words(mine) and words(mine) == words(theirs) for mine in names for theirs in known
        ):
            continue
        # Last, for the few of the same issuer: these read every row, or bars.
        if any((r["start_date"] or date.min) < start for r in lines.of(owner)):
            continue
        opens = lines.next(row["symbol"], start)
        if opens is not None and _close(opens[1], item.closed):
            found.append(owner)
    return found[0] if len(set(found)) == 1 else None


def _make_room(item: _Stretch, owner: str, lines: _Lines, listings: dict, schema: dict) -> bool:
    """Clear *owner* of its other tickers for the stretch: none traded, or it was not theirs."""
    beside = [r for r in lines.of(owner) if _overlaps(r, item.first, item.last)]
    traded, idle = [], []
    for row in beside:
        first = max(row["start_date"] or date.min, item.first)
        last = min(row["end_date"] or NEVER, item.last)
        (traded if lines.traded(row["symbol"], first, last) else idle).append(row)
    if traded:
        figis = set(item.said("share_class_figi"))
        theirs = [_classed(row, listings) for row in traded]
        if not figis or any(not found or found & figis for found in theirs):
            return False
        _part(traded, item, owner, lines, listings, schema)
    for row in idle:
        _cut(row, item, lines)
    return True


def _classed(row: dict, listings: dict) -> set[str]:
    """The share-class FIGIs the directory gave a ticker on the days of an interval."""
    return {
        record["share_class_figi"]
        for day, record in listings.get(row["symbol"], ())
        if record.get("share_class_figi") and _covers(row, day)
    }


def _cut(row: dict, item: _Stretch, lines: _Lines) -> None:
    """Take a stretch's days out of an interval of the same security with no bars then."""
    first, last, symbol = item.first, item.last, row["symbol"]
    start, end = row["start_date"], row["end_date"]
    after = (end is None or end > last) and lines.traded(symbol, last + DAY, end or NEVER)
    before = start is None or start < first
    # THRMV, ELOXD: a letter added for a few days, not the ticker before the first one.
    if start is None and symbol.startswith(item.symbol) and symbol[len(item.symbol) :].isalpha():
        before = lines.traded(symbol, date.min, first - DAY)
    if after:
        rest = dict(row, start_date=last + DAY, start_basis="stated")
        if before:
            lines.rows.append(rest)
        else:
            row.update(rest)
            return
    if before:
        row.update(end_date=first - DAY, status="renamed")
    else:
        lines.rows.remove(row)


def _part(
    traded: list[dict], item: _Stretch, owner: str, lines: _Lines, listings: dict, schema: dict
) -> None:
    """Make the tickers another class traded under a security of their own."""
    moved = sorted(traded, key=lambda row: row["start_date"] or date.min)
    latest = moved[-1]
    figi = sorted(_classed(latest, listings))[-1]
    record = [r for day, r in listings[latest["symbol"]] if _covers(latest, day)][-1]
    if figi not in lines.index:
        lines.index[figi] = _described(figi, latest["symbol"], record, None, schema)
    for row in moved:
        row.update(security_id=figi, status="renamed", basis="dated_directory")
    latest["status"] = "delisted"


def _described(key: str, symbol: str, record: dict, description: str | None, schema: dict) -> dict:
    """A row of ``securities`` for a ticker's holder, as a source described it then."""
    kind = record.get("type")
    if kind == "INDEX":  # what the directory called funds in 2016
        kind = "ETF"
    row = dict(
        security_id=key,
        symbol=symbol,
        name=record.get("name") or description,
        asset_type=kind,
        type_basis="vendor" if kind else None,
        exchange=record.get("primary_exchange"),
        cik=record.get("cik"),
        figi=record.get("composite_figi"),
        share_class_figi=key if ids.is_figi(key) else None,
        figi_source="massive" if ids.is_figi(key) else None,
        active=False,
        delist_date=None,
        source="massive" if record else "sec",
        cik_check="unknown" if record.get("cik") else "none",
    )
    if kind is None:
        from usequity.datasets.securities.source import SECURITIES_SCHEMA

        row = types.infer(pl.DataFrame([row], schema=SECURITIES_SCHEMA)).row(0, named=True)
    return row


def _start(item: _Stretch, lines: _Lines, since: date | None, owner: str) -> dict:
    """The stretch's start: not known where the ticker traded as the lake begins."""
    earlier = [
        row
        for row in lines.rows
        if row["line"] == "regular"
        and (row["symbol"] == item.symbol or row["security_id"] == owner)
        and (row["start_date"] or date.min) < item.first
    ]
    if since is not None and item.first <= since and not earlier:
        return {"start_date": None, "start_basis": "unknown"}
    return {"start_date": item.first, "start_basis": "first_bar"}


def _interval(item: _Stretch, owner: str, lines: _Lines, since: date | None) -> dict:
    record = item.records[-1][1] if item.records else {}
    holder = lines.index[owner]
    return dict(
        symbol=item.symbol,
        **_start(item, lines, since, owner),
        end_date=item.last,
        security_id=owner,
        name=record.get("name") or holder.get("name"),
        asset_type=holder.get("asset_type"),
        exchange=record.get("primary_exchange") or holder.get("exchange"),
        basis="dated_directory" if item.records else "dated_cusip",
        line="regular",
        status="delisted",
    )


def _found(
    item: _Stretch, figi: str | None, lines: _Lines, schema: dict, since: date | None
) -> None:
    """A security of its own for a stretch no known security held."""
    start = _start(item, lines, since, "")["start_date"]
    key = figi or ids.mint(item.symbol, start.isoformat() if start else "unknown")
    if key in lines.index:
        key = ids.mint(item.symbol, start.isoformat() if start else "unknown", str(item.last))
    record = item.records[-1][1] if item.records else {}
    description = item.descriptions[-1] if item.descriptions else None
    lines.index[key] = _described(key, item.symbol, record, description, schema)
    lines.rows.append(_interval(item, key, lines, since))


def _give(item: _Stretch, owner: str, lines: _Lines, since: date | None) -> None:
    """Add the stretch to *owner*, joined to its next interval of the same ticker."""
    held = lines.of(owner)
    after = [r for r in held if (r["start_date"] or date.min) > item.last]
    following = min(after, key=lambda r: r["start_date"], default=None)
    before = [r for r in held if (r["end_date"] or NEVER) < item.first]
    previous = max(before, key=lambda r: r["end_date"], default=None)
    if (
        following is not None
        and following["symbol"] == item.symbol
        and not lines.traded(item.symbol, item.last + DAY, following["start_date"] - DAY)
        and not _another(item, following, lines)
    ):
        start = _start(item, lines, since, owner)
        if (
            previous is not None
            and previous["symbol"] == item.symbol
            and not _another(item, previous, lines, before=True)
        ):
            following.update(start_date=previous["start_date"], start_basis=previous["start_basis"])
            lines.rows.remove(previous)
        else:
            following.update(start)
        return
    if (
        previous is not None
        and previous["symbol"] == item.symbol
        and not _another(item, previous, lines, before=True)
    ):
        previous.update(end_date=item.last)
        row = previous
    else:
        row = _interval(item, owner, lines, since)
        lines.rows.append(row)
    if following is not None:
        row["status"] = "renamed"
        return
    # The stretch is now the security's last: the ticker it was known by.
    for other in held:
        if other is not row and other["status"] in ("delisted", "listed"):
            other["status"] = "renamed"
    row["status"] = "delisted"
    record = lines.index[owner]
    if not record.get("active"):
        described = item.records[-1][1] if item.records else {}
        record.update(
            symbol=item.symbol,
            name=described.get("name") or record.get("name"),
            exchange=described.get("primary_exchange") or record.get("exchange"),
            delist_date=None,
        )


def _another(item: _Stretch, row: dict, lines: _Lines, before: bool = False) -> bool:
    """Whether some other security held the ticker between the stretch and an interval."""
    first, last = (
        (row["end_date"] + DAY, item.first - DAY)
        if before
        else (item.last + DAY, row["start_date"] - DAY)
    )
    return (
        any(
            r["symbol"] == item.symbol and r is not row and _overlaps(r, first, last)
            for r in lines.rows
            if r["line"] == "regular"
        )
        if first <= last
        else False
    )
