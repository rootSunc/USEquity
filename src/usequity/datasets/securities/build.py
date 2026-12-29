"""From what the sources say to securities and the intervals their tickers held.

The evidence, and what each piece can and cannot say:

* The reference list has one record per ticker: its current holder, or its
  last one with the day it was delisted. A reused ticker's earlier holder is
  not in it, and no record says when a ticker was first used.
* A name change says a security went from one ticker to another on a day.
  These are dense from 2020 on and sparse before. Where the new ticker left
  that security again, the holder the list has now is another one.
* Two tickers with one FIGI, of which at most one is listed, are one security
  that changed ticker when the earlier one was delisted.

An interval is made only where something says so. While intervals are
joined, a ticker's record starts at ``FLOOR`` ("since before anything says
otherwise") unless a name change or an earlier holder bounds it, so a reused
ticker whose earlier holder left no trace is attributed to its current
holder for the whole past. On output such a start becomes the ticker's
first stored bar when that dates a listing inside the lake's span, and is
otherwise left empty: not known (:func:`listing_start`).

* Records with one share-class FIGI are one class of shares, whatever their
  tickers: they are one security.

A security's ``security_id`` is its share-class FIGI. A FIGI is in the public
domain, stays with the share class through ticker and exchange changes and is
never given to another security, so two lakes built apart give a security the
same identifier. A security no record gives a FIGI gets a provisional one
here, ``US`` and seven digits, which :func:`~usequity.datasets.securities.ids.assign`
replaces with a hash of its first ticker and start once when-issued lines
have joined their securities.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta

from usequity.symbols import test_issue

FLOOR = date(1970, 1, 1)
#: A delisting this close to a name change is the name change.
_SAME_EVENT = timedelta(days=7)
#: A change of a ticker that already changed this shortly before repeats or corrects it.
_REPEATED = timedelta(days=30)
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
    #: Where the FIGIs came from: the reference list's vendor, or ``openfigi``.
    figi_source: str | None = None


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


def settle_repeats(
    renames: list[Rename], traded: Callable[[str, date, date], bool] | None = None
) -> list[Rename]:
    """One change per event: a ticker changed again within ``_REPEATED`` repeats the change.

    The source reports some changes twice, days apart, and sometimes corrects
    the new ticker (WE to WEWKQ on 2023-11-08, then WE to WEWKQ and WE to
    WEKWQ on 11-16). Of such a run the change kept is the first dated on or
    after which the old ticker no longer traded (``traded(ticker, first,
    last)`` says whether it has bars in that span): CISSV traded on 2023-06-21,
    so of 06-21 and 06-22 the change is the 22nd's. With no such evidence the
    first is kept: a change dated too early leaves the old ticker's last days
    without a security, one dated too late gives the new ticker's first days
    to whoever held it before. A change reported again after its old ticker had
    traded on for longer (DEVS to DEVSF in 2025 and 2026) had not happened yet.
    """
    kept: list[Rename] = []
    by_old: dict[str, list[Rename]] = {}
    back: dict[str, list[date]] = {}
    for change in sorted(renames, key=lambda item: (item.day, item.old, item.new)):
        by_old.setdefault(change.old, []).append(change)
        back.setdefault(change.new, []).append(change.day)

    def premature(earlier: Rename, later: Rename) -> bool:
        """Whether the old ticker traded on from the first report to the second."""
        return (
            traded is not None
            and earlier.new == later.new
            and traded(earlier.old, earlier.day + _SAME_EVENT, later.day - _ONE_DAY)
            and not any(earlier.day <= day <= later.day for day in back.get(earlier.old, ()))
        )

    for old, changes in by_old.items():
        run: list[Rename] = []
        for change in [*changes, None]:
            if change is not None and run and change.day - run[0].day <= _REPEATED:
                run.append(change)
                continue
            if change is not None and run and premature(run[-1], change):
                run = [change]
                continue
            if run:
                end = run[-1].day
                fitting = [
                    item for item in run if traded is not None and not traded(old, item.day, end)
                ]
                day = (fitting[0] if fitting else run[0]).day
                # Records of one day are one change under several spellings of the
                # new ticker (BITE.WS to ABVEW and to ABVE.W): all of them stand.
                kept.extend(item for item in run if item.day == day)
            run = [change] if change is not None else []
    return sorted(kept, key=lambda item: (item.day, item.old, item.new))


def drop_untraded_swaps(
    renames: list[Rename], traded: Callable[[str, date, date], bool] | None = None
) -> list[Rename]:
    """Drop the untraded half of a reciprocal rename.

    Alpaca sometimes reports both ``GLT`` to ``MAGN`` and ``MAGN`` to ``GLT``
    when a company takes a new ticker, on the same day or a day apart
    (``settle_repeats`` can move one half). Only the old ticker that had
    bars is the rename; the reverse would give the reused ticker the other
    company's history. A true swap, where both tickers traded the day
    before, keeps both changes. With no bar evidence both stand.
    """
    if traded is None:
        return renames
    drop: set[int] = set()
    for i, change in enumerate(renames):
        if id(change) in drop:
            continue
        for pair in renames[i + 1 :]:
            if id(pair) in drop:
                continue
            if (pair.old, pair.new) != (change.new, change.old):
                continue
            if abs(pair.day - change.day) > _SAME_EVENT:
                continue
            before = min(change.day, pair.day) - _ONE_DAY
            held = traded(change.old, FLOOR, before)
            other = traded(pair.old, FLOOR, before)
            if held and not other:
                drop.add(id(pair))
            elif other and not held:
                drop.add(id(change))
            break
    return [change for change in renames if id(change) not in drop]


def build(
    tickers: list[Ticker],
    renames: list[Rename],
    previous: list[tuple[str, date, date | None, str]] = (),
    traded: Callable[[str, date, date], bool] | None = None,
    retired: list[Ticker] = (),
    first_bar: Callable[[str], date | None] | None = None,
    since: date | None = None,
    today: date | None = None,
) -> tuple[list[dict], list[dict]]:
    """The rows of ``securities`` and of ``security_attributes``.

    *previous* is the stored ``security_attributes`` as (symbol, start, end,
    security_id), an unknown start empty: identifiers are taken from it where
    intervals still overlap. *first_bar* (a ticker's first stored bar) and
    *since* (the lake's first session) date the first interval of a ticker
    no change starts (:func:`listing_start`).
    *traded* (whether a ticker has stored bars in a span) settles a change the
    source reports twice (:func:`settle_repeats`) and a same-day swap whose
    reverse ticker never traded (:func:`drop_untraded_swaps`). *retired* are delisted
    records the list no longer has, because their ticker went to another
    security: each keeps its ticker up to its delisting, and the ticker's
    holder now starts after it. *today* is the day the list was read: it can
    still have the old ticker of a change of the last week.
    """
    renames = drop_untraded_swaps(
        settle_repeats(
            [
                change
                for change in renames
                if not (test_issue(change.old) or test_issue(change.new))
            ],
            traded,
        ),
        traded,
    )
    current = {
        record.symbol: _Interval(record.symbol, FLOOR, record.delisted, "directory", record)
        for record in tickers
        if not test_issue(record.symbol)
    }
    extra: dict[str, list[_Interval]] = {}
    for record in sorted(retired, key=lambda item: (item.symbol, item.delisted)):
        if test_issue(record.symbol):
            continue
        held = extra.setdefault(record.symbol, [])
        start = held[-1].end + _ONE_DAY if held else FLOOR
        holder = current.get(record.symbol)
        if (
            record.delisted is None
            or record.delisted < start
            or (holder is not None and holder.end is not None and holder.end <= record.delisted)
        ):
            continue
        held.append(_Interval(record.symbol, start, record.delisted, "retired", record))
        if holder is not None and holder.start <= record.delisted:
            holder.start = record.delisted + _ONE_DAY
            holder.basis = "name_change" if holder.basis == "directory" else holder.basis

    renames = [
        change
        for change in renames
        if change.old != change.new and _TICKER.match(change.old) and _TICKER.match(change.new)
    ]
    leaving: dict[str, list[Rename]] = {}
    for change in renames:
        leaving.setdefault(change.old, []).append(change)

    def ends(record: _Interval, successor: _Interval | None, day: date) -> bool:
        """Whether a change of the record's ticker on *day* ends the record itself."""
        if record.start >= day:
            return False
        if record.end is not None and abs(record.end - day) <= _SAME_EVENT:
            return True
        if record.record.active:
            # Unless the list lags behind the change: it has the old ticker
            # and not yet the new one (HTCO to HTI, read that day).
            return (
                today is not None
                and today - day <= _SAME_EVENT
                and (successor is None or not successor.record.active)
            )
        # The list still has the old ticker, inactive, under the same CIK:
        # the company renamed and the vendor kept the old record (GLT to MAGN).
        if (
            successor is not None
            and record.record.cik
            and record.record.cik == successor.record.cik
        ):
            return True
        # Inactive with no date, and no trade since: the change is its end (FMTO to FMTOF).
        return (
            record.end is None
            and traded is not None
            and not traded(record.symbol, day + _SAME_EVENT, date.max)
        )

    def passes_on(record: _Interval, day: date) -> bool:
        """Whether whoever takes the ticker on *day* leaves it before the record's holder came."""
        after = next((item for item in leaving.get(record.symbol, ()) if item.day > day), None)
        return (
            after is not None
            and (record.end is None or record.end >= after.day)
            and not ends(record, current.get(after.new), after.day)
        )

    for change in renames:
        day, before = change.day, change.day - _ONE_DAY
        # The interval under the old ticker that this change ends.
        record = current.get(change.old)
        open_earlier = [
            item for item in extra.get(change.old, []) if item.end is None and item.start < day
        ]
        if open_earlier:
            old = open_earlier[-1]
            old.end = before
        elif record is not None and ends(record, current.get(change.new), day):
            old = record
            if old.end is None or abs(old.end - day) > _SAME_EVENT:
                old.basis = "name_change"
            old.end = before
        else:
            closed = [item.end for item in extra.get(change.old, []) if item.end and item.end < day]
            if record is not None and record.end is not None and record.end < before:
                closed.append(record.end)
            start = max(closed) + _ONE_DAY if closed else FLOOR
            old = _Interval(change.old, start, before, "name_change")
            extra.setdefault(change.old, []).append(old)
        # Whatever holds the ticker now took it over afterwards.
        if record is not None and record is not old and (record.end is None or record.end >= day):
            record.start = max(record.start, day)
        # The interval under the new ticker that this change starts, which is
        # its holder then: one retired since (Sonnet as SONN), else the list's.
        record = next(
            (
                item
                for item in extra.get(change.new, [])
                if item.record is not None and item.end > day + _SAME_EVENT
            ),
            current.get(change.new),
        )
        lagging = old.record is not None and old.record.active
        if (
            record is not None
            and (record.end is None or record.end >= day)
            and not passes_on(record, day)
            and not (lagging and record.record is not None and not record.record.active)
        ):
            new = record
            new.start = max(new.start, day)
        else:
            new = _Interval(change.new, day, None, "name_change")
            extra.setdefault(change.new, []).append(new)
        if new.basis == "directory" and new.start > FLOOR:
            new.basis = "name_change"
        _join(old, new)

    def first_day(symbol: str, end: date) -> date | None:
        """The day *symbol* began to trade, when that is in the week up to *end*.

        The list dates a delisting on the first day under the new ticker
        (TMK on 2019-08-09, GL's first day).
        """
        cut = end - _SAME_EVENT
        if traded is None or traded(symbol, FLOOR, cut):
            return None
        days = (cut + _ONE_DAY * n for n in range(1, _SAME_EVENT.days + 1))
        return next((day for day in days if traded(symbol, day, day)), None)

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
            if later.start == FLOOR:
                handover = first_day(later.symbol, earlier.end)
                if handover is not None and handover > earlier.start:
                    earlier.end, following = handover - _ONE_DAY, handover
            if later.start <= earlier.end:
                later.start, later.basis = following, "figi"
            _join(earlier, later)

    # A share-class FIGI joins its tickers one after another. A ticker whose
    # start nothing stated starts the day after the previous one ended, and
    # the span it gives up, where it traded, belongs to whoever held it
    # before, and it starts on its first day of trading in the previous
    # ticker's last week; a stated start stands, and a previous end within a week of it
    # gives way. Of two that traded side by side (a stock and its rights, two
    # series of a note), one keeps the FIGI. When-issued and other suffixed
    # lines (``AFIw``), whose dates the list gets wrong, keep their own.
    by_class: dict[str, list[_Interval]] = {}
    for item in current.values():
        if (
            item.record.share_class_figi
            and _TICKER.match(item.symbol)
            and item.symbol.upper() == item.symbol
        ):
            by_class.setdefault(item.record.share_class_figi, []).append(item)
    unclassed: set[int] = set()

    def preferred(item: _Interval) -> tuple:
        return (item.record.figi_source == "openfigi", len(item.symbol), item.symbol)

    def side_by_side(earlier: _Interval, later: _Interval) -> bool:
        if earlier.root() is later.root():
            return False
        if earlier.end is None or (later.end is not None and later.end <= earlier.end):
            return True
        return later.start > FLOOR and later.start + _SAME_EVENT <= earlier.end

    for group in by_class.values():
        group.sort(key=lambda item: (item.end is None, item.end or FLOOR, *preferred(item)))
        chain: list[_Interval] = []
        for later in group:
            if chain and side_by_side(chain[-1], later):
                keep, drop = sorted((chain[-1], later), key=preferred)
                unclassed.add(id(drop))
                chain[-1] = keep
                continue
            chain.append(later)
        for earlier, later in zip(chain, chain[1:], strict=False):
            if earlier.root() is later.root():
                continue
            if later.start <= earlier.end:
                if later.start > FLOOR:
                    earlier.end = later.start - _ONE_DAY
                else:
                    cut = earlier.end - _SAME_EVENT
                    if traded is not None and traded(later.symbol, FLOOR, cut):
                        if not any(
                            item.start <= earlier.end for item in extra.get(later.symbol, [])
                        ):
                            held = _Interval(later.symbol, FLOOR, earlier.end, "earlier_holder")
                            extra.setdefault(later.symbol, []).append(held)
                    else:
                        handover = first_day(later.symbol, earlier.end)
                        if handover is not None:
                            earlier.end = handover - _ONE_DAY
                    later.start, later.basis = earlier.end + _ONE_DAY, "figi"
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
        known.setdefault(symbol, []).append((start or FLOOR, end, security_id))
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
                if _ID.match(security_id or "") and _overlap(item.start, item.end, start, end)
            }
        )

    def figi_of(chain: list[_Interval]) -> str | None:
        """The share-class FIGI of the chain's latest record that has one."""
        listed = sorted(
            (
                item
                for item in chain
                if item.record is not None
                and item.record.share_class_figi
                and id(item) not in unclassed
            ),
            key=lambda item: (item.end is None, item.end or FLOOR, item.start),
        )
        return listed[-1].record.share_class_figi if listed else None

    # A security is first of all what its latest ticker was called before: when
    # new evidence splits a stored interval between two securities, the one
    # that still holds the ticker keeps the identifier.
    assigned: dict[int, str] = {}
    taken: set[str] = set()
    for number, chain in enumerate(ordered):
        figi = figi_of(chain)
        if figi is not None and figi not in taken:
            assigned[number] = figi
            taken.add(figi)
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
                "asset_type": record.type,
                "exchange": record.exchange,
                "cik": record.cik,
                "figi": record.figi,
                "share_class_figi": record.share_class_figi,
                "figi_source": record.figi_source,
                "active": active,
                "delist_date": None if active else latest.end,
                "source": "massive",
            }
        )
        for item in chain:
            start, start_basis = _start(item, first_bar, since)
            ticker = item.record
            history.append(
                {
                    "symbol": item.symbol,
                    "start_date": start,
                    "end_date": item.end,
                    "security_id": security_id,
                    "name": ticker.name if ticker else None,
                    "asset_type": ticker.type if ticker else None,
                    "exchange": ticker.exchange if ticker else None,
                    "basis": item.basis,
                    "start_basis": start_basis,
                    "status": "listed"
                    if item.end is None
                    else ("delisted" if item is latest else "renamed"),
                }
            )
    return securities, history


def _start(
    item: _Interval, first_bar: Callable[[str], date | None] | None, since: date | None
) -> tuple[date | None, str]:
    """An interval's start and what says so (see :func:`listing_start`)."""
    if item.start > FLOOR:
        return item.start, "stated"
    return listing_start(item.symbol, item.end, first_bar, since)


def listing_start(
    symbol: str,
    end: date | None,
    first_bar: Callable[[str], date | None] | None,
    since: date | None,
) -> tuple[date | None, str]:
    """The start of a ticker's first interval, which no change states.

    Its first stored bar, when that is after the lake's first session *since*
    and inside the interval: the ticker began trading then. Otherwise the
    start is not known: it was trading when the bars begin, or never traded.
    """
    first = first_bar(symbol) if first_bar is not None else None
    if first is not None and since is not None and first > since and (end is None or first <= end):
        return first, "first_bar"
    return None, "unknown"
