"""The sessions of the US listed-equity market (NYSE and Nasdaq keep the same days and hours).

Regular hours only: 09:30 to 16:00 Eastern, 13:00 on an early close. The
holidays follow NYSE Rule 7.2 and are computed, so the calendar reaches as far
ahead as it is asked to; a closure nobody could compute (a day of mourning, a
storm) is listed in ``UNSCHEDULED_CLOSURES`` when it happens.

Checked against an independent calendar (``exchange_calendars``) from 1994,
where EDGAR's filings start: the closures and early closes no rule gives
before 2016 are listed below.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")
UTC = ZoneInfo("UTC")
#: The first day the rules below are checked for.
FIRST_DAY = date(1994, 1, 1)

OPEN = time(9, 30)
CLOSE = time(16, 0)
EARLY_CLOSE = time(13, 0)

#: Whole-day closures that follow no rule.
UNSCHEDULED_CLOSURES: dict[date, str] = {
    date(1994, 4, 27): "National Day of Mourning for Richard Nixon",
    date(2001, 9, 11): "September 11 attacks",
    date(2001, 9, 12): "September 11 attacks",
    date(2001, 9, 13): "September 11 attacks",
    date(2001, 9, 14): "September 11 attacks",
    date(2004, 6, 11): "National Day of Mourning for Ronald Reagan",
    date(2007, 1, 2): "National Day of Mourning for Gerald Ford",
    date(2012, 10, 29): "Hurricane Sandy",
    date(2012, 10, 30): "Hurricane Sandy",
    date(2018, 12, 5): "National Day of Mourning for George H. W. Bush",
    date(2025, 1, 9): "National Day of Mourning for Jimmy Carter",
}

#: Early closes no rule below gives: with July 4 on a Thursday the Friday after
#: closed early instead of the 3rd, and some years closed early after Christmas
#: or on New Year's Eve.
EXTRA_EARLY_CLOSES = frozenset(
    {
        date(1996, 7, 5),
        date(1997, 12, 26),
        date(1999, 12, 31),
        date(2002, 7, 5),
        date(2003, 12, 26),
    }
)
#: July 3rds that were full sessions, in the years the 5th closed early.
FULL_SESSIONS = frozenset({date(1996, 7, 3), date(2002, 7, 3)})
#: NYSE first closed for Martin Luther King Jr. Day in this year.
MLK_FROM = 1998

MONDAY, THURSDAY, FRIDAY, SATURDAY, SUNDAY = 0, 3, 4, 5, 6


@dataclass(frozen=True)
class Session:
    day: date
    open_at: datetime
    close_at: datetime
    early_close: bool


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """The *n*-th *weekday* of the month; ``n=-1`` is the last one."""
    if n > 0:
        first = date(year, month, 1)
        return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))
    last = date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def easter(year: int) -> date:
    """Easter Sunday in the Gregorian calendar (the anonymous algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    month, day = divmod(h + m - 7 * n + 114, 31)
    return date(year, month, day + 1)


def _observed(day: date, *, saturday_moves: bool = True) -> date | None:
    """The weekday a fixed-date holiday closes the market on, if any."""
    if day.weekday() == SUNDAY:
        return day + timedelta(days=1)
    if day.weekday() == SATURDAY:
        return day - timedelta(days=1) if saturday_moves else None
    return day


def holidays(year: int) -> dict[date, str]:
    """The days of *year* the market is closed for a holiday, with the holiday's name."""
    fixed = {
        # A New Year's Day on Saturday is not observed: the Friday before ends
        # the year's accounting period, and the rule keeps the market open on it.
        "New Year's Day": _observed(date(year, 1, 1), saturday_moves=False),
        "Independence Day": _observed(date(year, 7, 4)),
        "Christmas Day": _observed(date(year, 12, 25)),
    }
    if year >= 2022:
        fixed["Juneteenth"] = _observed(date(year, 6, 19))
    floating = {
        "Martin Luther King Jr. Day": _nth_weekday(year, 1, MONDAY, 3)
        if year >= MLK_FROM
        else None,
        "Washington's Birthday": _nth_weekday(year, 2, MONDAY, 3),
        "Good Friday": easter(year) - timedelta(days=2),
        "Memorial Day": _nth_weekday(year, 5, MONDAY, -1),
        "Labor Day": _nth_weekday(year, 9, MONDAY, 1),
        "Thanksgiving Day": _nth_weekday(year, 11, THURSDAY, 4),
    }
    found = {day: name for name, day in {**fixed, **floating}.items() if day is not None}
    found.update({day: name for day, name in UNSCHEDULED_CLOSURES.items() if day.year == year})
    return found


def _early_closes(year: int) -> set[date]:
    """Days that close at 13:00, when they are sessions at all."""
    found = {
        _nth_weekday(year, 11, THURSDAY, 4) + timedelta(days=1),  # the day after Thanksgiving
        date(year, 7, 3),
        date(year, 12, 24),
    }
    return (found - FULL_SESSIONS) | {day for day in EXTRA_EARLY_CLOSES if day.year == year}


# SEC filing closures can be exchange sessions, including early closes.
# https://www.sec.gov/submit-filings/edgar-news-announcements/edgar-will-be-closed-dec-24-2026-dec-25-2026
EDGAR_CLOSURES = frozenset({date(2026, 12, 24)})


def edgar_open(day: date) -> bool:
    """Whether EDGAR ordinarily processes filings on this Eastern calendar date."""
    year = day.year
    federal = {
        _observed(date(year, 1, 1)),
        _observed(date(year + 1, 1, 1)),
        _nth_weekday(year, 1, MONDAY, 3),
        _nth_weekday(year, 2, MONDAY, 3),
        _nth_weekday(year, 5, MONDAY, -1),
        _observed(date(year, 7, 4)),
        _nth_weekday(year, 9, MONDAY, 1),
        _nth_weekday(year, 10, MONDAY, 2),
        _observed(date(year, 11, 11)),
        _nth_weekday(year, 11, THURSDAY, 4),
        _observed(date(year, 12, 25)),
    }
    if year >= 2021:
        federal.add(_observed(date(year, 6, 19)))
    return (
        day.weekday() < SATURDAY
        and day not in federal
        and day not in UNSCHEDULED_CLOSURES
        and day not in EDGAR_CLOSURES
    )


def sessions(start: date, end: date) -> list[Session]:
    """Every session from *start* to *end*, both included, in order."""
    found = []
    closed: dict[int, dict[date, str]] = {}
    early: dict[int, set[date]] = {}
    day = start
    while day <= end:
        year = day.year
        if year not in closed:
            closed[year], early[year] = holidays(year), _early_closes(year)
        if day.weekday() < SATURDAY and day not in closed[year]:
            short = day in early[year]
            found.append(
                Session(
                    day,
                    datetime.combine(day, OPEN, EASTERN).astimezone(UTC),
                    datetime.combine(day, EARLY_CLOSE if short else CLOSE, EASTERN).astimezone(UTC),
                    short,
                )
            )
        day += timedelta(days=1)
    return found
