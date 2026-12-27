"""The session calendar: the rules, and an independent calendar they are checked against."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from usequity.calendar import FIRST_DAY, easter, holidays, sessions


def _days(start, end):
    return [session.day for session in sessions(start, end)]


def test_weekends_and_holidays_are_not_sessions():
    assert _days(date(2024, 6, 28), date(2024, 7, 8)) == [
        date(2024, 6, 28),
        date(2024, 7, 1),
        date(2024, 7, 2),
        date(2024, 7, 3),
        date(2024, 7, 5),
        date(2024, 7, 8),
    ]


@pytest.mark.parametrize(
    "day, name",
    [
        (date(2024, 3, 29), "Good Friday"),
        (date(2023, 1, 2), "New Year's Day"),  # the first fell on a Sunday
        (date(2021, 12, 24), "Christmas Day"),  # the 25th fell on a Saturday
        (date(2022, 6, 20), "Juneteenth"),  # first observed in 2022, on a Monday
        (date(2018, 12, 5), "National Day of Mourning for George H. W. Bush"),
        (date(2001, 9, 11), "September 11 attacks"),
        (date(2012, 10, 30), "Hurricane Sandy"),
        (date(1999, 1, 18), "Martin Luther King Jr. Day"),
    ],
)
def test_a_holiday_closes_the_day_it_is_observed_on(day, name):
    assert holidays(day.year)[day] == name
    assert _days(day, day) == []


def test_a_new_years_day_on_saturday_is_not_observed():
    assert _days(date(2021, 12, 31), date(2021, 12, 31)) == [date(2021, 12, 31)]
    assert date(2021, 12, 31) not in holidays(2021)
    assert date(2022, 1, 1) not in holidays(2022)


def test_juneteenth_was_a_session_before_2022():
    assert _days(date(2021, 6, 18), date(2021, 6, 18)) == [date(2021, 6, 18)]


def test_easter():
    assert [easter(year) for year in (2016, 2019, 2024, 2025)] == [
        date(2016, 3, 27),
        date(2019, 4, 21),
        date(2024, 3, 31),
        date(2025, 4, 20),
    ]


def test_hours_are_eastern_and_stored_in_utc():
    summer, short, winter = sessions(date(2024, 7, 2), date(2024, 7, 3)) + sessions(
        date(2024, 12, 2), date(2024, 12, 2)
    )
    assert summer.open_at == datetime(2024, 7, 2, 13, 30, tzinfo=UTC)
    assert summer.close_at == datetime(2024, 7, 2, 20, 0, tzinfo=UTC)
    assert not summer.early_close
    assert short.early_close and short.close_at == datetime(2024, 7, 3, 17, 0, tzinfo=UTC)
    assert winter.open_at == datetime(2024, 12, 2, 14, 30, tzinfo=UTC)
    assert winter.close_at == datetime(2024, 12, 2, 21, 0, tzinfo=UTC)


def test_early_closes_only_on_days_that_are_sessions():
    early = {
        session.day
        for session in sessions(date(2020, 1, 1), date(2022, 12, 31))
        if session.early_close
    }
    assert early == {
        date(2020, 11, 27),
        date(2020, 12, 24),
        date(2021, 11, 26),
        date(2022, 11, 25),
    }


def test_the_sessions_match_an_independent_calendar():
    """Every session and every early close since 2016, against ``exchange_calendars``."""
    xcals = pytest.importorskip("exchange_calendars")
    theirs = xcals.get_calendar("XNYS", start=FIRST_DAY.isoformat())
    last = min(theirs.last_session.date(), date(date.today().year + 1, 12, 31))
    their_days = [stamp for stamp in theirs.sessions if stamp.date() <= last]
    ours = sessions(FIRST_DAY, last)
    assert [session.day for session in ours] == [stamp.date() for stamp in their_days]
    opens = {stamp.date(): theirs.session_open(stamp).to_pydatetime() for stamp in their_days}
    closes = {stamp.date(): theirs.session_close(stamp).to_pydatetime() for stamp in their_days}
    assert [session.day for session in ours if session.open_at != opens[session.day]] == []
    assert [session.day for session in ours if session.close_at != closes[session.day]] == []
    assert len(ours) > 2500
