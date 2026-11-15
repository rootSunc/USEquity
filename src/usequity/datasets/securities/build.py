"""From what the sources say to securities and the intervals their tickers held.

The evidence, and what each piece can and cannot say:

* The reference list has one record per ticker: its current holder, or its
  last one with the day it was delisted. A reused ticker's earlier holder is
  not in it, and no record says when a ticker was first used.
* A name change says a security went from one ticker to another on a day.
  These are dense from 2020 on and sparse before.
* Two tickers with one FIGI, of which at most one is listed, are one security
  that changed ticker when the earlier one was delisted.

An interval is made only where something says so. A ticker's record starts
at ``FLOOR`` ("since before anything says otherwise") unless a name change
or an earlier holder bounds it, so a reused ticker whose earlier holder left
no trace is attributed to its current holder for the whole past.

Identifiers are kept across builds: an interval that overlaps one of the
previous build under the same ticker takes that build's ``security_id``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

FLOOR = date(1970, 1, 1)
#: A delisting this close to a name change is the name change.
_SAME_EVENT = timedelta(days=7)
_ONE_DAY = timedelta(days=1)
#: A ticker, as opposed to the CUSIP some name changes carry in its place.
_TICKER = re.compile(r"^[A-Z][A-Za-z.]*$")
_ID = re.compile(r"^US(\d{7})$")


@dataclass(frozen=True)
class Ticker:
    """One record of the reference list."""

    symbol: str
    name: str | None = None
    type: str | None = None
    exchange: str | None = None
    cik: str | None = None
    figi: str | None = None
    share_class_figi: str | None = None
    active: bool = True
    delisted: date | None = None


@dataclass(frozen=True)
class Rename:
    old: str
    new: str
    day: date


@dataclass
class _Interval:
    symbol: str
    start: date
    end: date | None
    basis: str
    record: Ticker | None = None
    parent: _Interval | None = None

    def root(self) -> _Interval:
        node = self
        while node.parent is not None:
            node = node.parent
        return node


def _join(a: _Interval, b: _Interval) -> None:
    left, right = a.root(), b.root()
    if left is not right:
        right.parent = left


def _overlap(a_start: date, a_end: date | None, b_start: date, b_end: date | None) -> bool:
    return (a_end is None or b_start <= a_end) and (b_end is None or a_start <= b_end)


def build(
    tickers: list[Ticker],
    renames: list[Rename],
    previous: list[tuple[str, date, date | None, str]] = (),
) -> tuple[list[dict], list[dict]]:
    """The rows of ``securities`` and of ``symbol_history``.

    *previous* is the stored ``symbol_history`` as (symbol, start, end,
    security_id): identifiers are taken from it where intervals still overlap.
    """
    current = {
        record.symbol: _Interval(record.symbol, FLOOR, record.delisted, "directory", record)
        for record in tickers
    }
    extra: dict[str, list[_Interval]] = {}

    for change in sorted(renames, key=lambda item: (item.day, item.old, item.new)):
        if change.old == change.new or not (
            _TICKER.match(change.old) and _TICKER.match(change.new)
        ):
            continue
        day, before = change.day, change.day - _ONE_DAY
        # The interval under the old ticker that this change ends.
        record = current.get(change.old)
        open_earlier = [
            item for item in extra.get(change.old, []) if item.end is None and item.start < day
        ]
        if open_earlier:
            old = open_earlier[-1]
            old.end = before
        elif (
            record is not None
            and record.end is not None
            and record.start < day
            and abs(record.end - day) <= _SAME_EVENT
        ):
            old = record
            old.end = before
        else:
            closed = [item.end for item in extra.get(change.old, []) if item.end and item.end < day]
            if record is not None and record.end is not None and record.end < before:
                closed.append(record.end)
            start = max(closed) + _ONE_DAY if closed else FLOOR
            old = _Interval(change.old, start, before, "name_change")
            extra.setdefault(change.old, []).append(old)
            # Whatever holds the ticker now took it over afterwards.
            if record is not None and (record.end is None or record.end >= day):
                record.start = max(record.start, day)
        # The interval under the new ticker that this change starts.
        record = current.get(change.new)
        if record is not None and (record.end is None or record.end >= day):
            new = record
            new.start = max(new.start, day)
        else:
            new = _Interval(change.new, day, None, "name_change")
            extra.setdefault(change.new, []).append(new)
        if new.basis == "directory" and new.start > FLOOR:
            new.basis = "name_change"
        _join(old, new)

    by_figi: dict[str, list[_Interval]] = {}
    for item in current.values():
        if item.record.figi and _TICKER.match(item.symbol) and item.symbol.upper() == item.symbol:
            by_figi.setdefault(item.record.figi, []).append(item)
    for group in by_figi.values():
        if len(group) < 2 or sum(item.end is None for item in group) > 1:
            continue
        group.sort(key=lambda item: (item.end is None, item.end or FLOOR, item.symbol))
        for earlier, later in zip(group, group[1:], strict=False):
            if earlier.root() is later.root():
                continue
            following = earlier.end + _ONE_DAY
            if later.end is not None and later.end < following:
                continue
            if later.start <= earlier.end:
                later.start, later.basis = following, "figi"
            _join(earlier, later)

    intervals = sorted(
        [*current.values(), *(item for items in extra.values() for item in items)],
        key=lambda item: (item.symbol, item.start),
    )
    # An interval whose end nothing stated stops where the ticker's next one starts.
    for earlier, later in zip(intervals, intervals[1:], strict=False):
        if earlier.symbol == later.symbol and (earlier.end is None or earlier.end >= later.start):
            earlier.end = later.start - _ONE_DAY
    chains: dict[int, list[_Interval]] = {}
    for item in intervals:
        chains.setdefault(id(item.root()), []).append(item)

    known: dict[str, list[tuple[date, date | None, str]]] = {}
    highest = 0
    for symbol, start, end, security_id in previous:
        known.setdefault(symbol, []).append((start, end, security_id))
        found = _ID.match(security_id or "")
        if found:
            highest = max(highest, int(found[1]))
    ordered = sorted(chains.values(), key=lambda items: (items[0].symbol, items[0].start))

    def last(chain: list[_Interval]) -> _Interval:
        return max(chain, key=lambda item: (item.end is None, item.end or FLOOR, item.start))

    def claims(items: list[_Interval]) -> list[str]:
        return sorted(
            {
                security_id
                for item in items
                for start, end, security_id in known.get(item.symbol, [])
                if security_id and _overlap(item.start, item.end, start, end)
            }
        )

    # A security is first of all what its latest ticker was called before: when
    # new evidence splits a stored interval between two securities, the one
    # that still holds the ticker keeps the identifier.
    assigned: dict[int, str] = {}
    taken: set[str] = set()
    for scope in (lambda chain: [last(chain)], lambda chain: chain):
        for number, chain in enumerate(ordered):
            if number in assigned:
                continue
            free = [candidate for candidate in claims(scope(chain)) if candidate not in taken]
            if free:
                assigned[number] = free[0]
                taken.add(free[0])
    securities, history = [], []
    for number, chain in enumerate(ordered):
        security_id = assigned.get(number)
        if security_id is None:
            highest += 1
            security_id = f"US{highest:07d}"
        listed = [item for item in chain if item.record is not None]
        latest = last(chain)
        described = (
            max(listed, key=lambda item: (item.end is None, item.end or FLOOR, item.start))
            if listed
            else None
        )
        record = described.record if described else Ticker(latest.symbol, active=False)
        active = any(item.record is not None and item.record.active for item in chain)
        securities.append(
            {
                "security_id": security_id,
                "symbol": latest.symbol,
                "name": record.name,
                "type": record.type,
                "exchange": record.exchange,
                "cik": record.cik,
                "figi": record.figi,
                "share_class_figi": record.share_class_figi,
                "active": active,
                "delisted": None if active else latest.end,
                "source": "massive",
            }
        )
        history.extend(
            {
                "symbol": item.symbol,
                "start_date": item.start,
                "end_date": item.end,
                "security_id": security_id,
                "basis": item.basis,
            }
            for item in chain
        )
    return securities, history
