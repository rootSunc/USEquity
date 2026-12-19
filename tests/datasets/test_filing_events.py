"""filing_events and earnings_announcements: 8-K items as events, and when each could be known."""

from __future__ import annotations

from datetime import UTC, date, datetime

import polars as pl

from usequity.calendar import sessions
from usequity.datasets import earnings_announcements, filing_events
from usequity.datasets.trading_calendar.derive import rows


def _filings(*rows) -> pl.DataFrame:
    return pl.DataFrame(
        rows,
        schema={
            "cik": pl.String,
            "accession": pl.String,
            "form": pl.String,
            "items": pl.String,
            "report_date": pl.Date,
            "filed": pl.Date,
            "accepted_at": pl.Datetime("us", "UTC"),
        },
        orient="row",
    )


def _at(*parts) -> datetime:
    return datetime(*parts, tzinfo=UTC)


def test_both_numberings_map_onto_one_vocabulary_and_exhibits_are_not_events():
    found = filing_events.derive(
        _filings(
            (
                "0000000001",
                "A1",
                "8-K",
                "2.02,9.01",
                date(2024, 5, 1),
                date(2024, 5, 1),
                _at(2024, 5, 1, 20, 5),
            ),
            (
                "0000000001",
                "A2",
                "8-K",
                "12,7",
                date(2003, 7, 1),
                date(2003, 7, 1),
                _at(2003, 7, 1, 21),
            ),
            # On the day the numbering changed, a filer still used the old one.
            (
                "0000000001",
                "A3",
                "8-K",
                "4",
                date(2004, 8, 23),
                date(2004, 8, 23),
                _at(2004, 8, 23, 15),
            ),
            (
                "0000000001",
                "A4",
                "8-K",
                "9",
                date(1999, 3, 1),
                date(1999, 3, 1),
                _at(1999, 3, 1, 15),
            ),
            (
                "0000000001",
                "A5",
                "8-K",
                "9",
                date(2001, 3, 1),
                date(2001, 3, 1),
                _at(2001, 3, 1, 15),
            ),
            (
                "0000000001",
                "A6",
                "8-K/A",
                "13, 4.02",
                date(2004, 1, 5),
                date(2004, 1, 5),
                _at(2004, 1, 5, 15),
            ),
            (
                "0000000001",
                "A7",
                "10-K",
                "2.02",
                date(2024, 2, 1),
                date(2024, 2, 1),
                _at(2024, 2, 1, 15),
            ),
        )
    )
    assert found.select("accession", "item", "event_type").rows() == [
        ("A1", "2.02", "earnings"),
        ("A2", "12", "earnings"),
        ("A3", "4", "auditor_change"),
        ("A4", "9", "unregistered_equity_sale"),
        ("A5", "9", "reg_fd"),
        ("A6", "13", "unclassified"),
        ("A6", "4.02", "non_reliance"),
    ]
    assert set(found["event_type"]) <= filing_events.EVENT_TYPES


def test_an_announcement_is_placed_against_its_session():
    events = filing_events.derive(
        _filings(
            # 2024-11-29 closed at 13:00 Eastern (18:00 UTC): 18:30 is after it.
            (
                "0000000001",
                "B1",
                "8-K",
                "2.02",
                None,
                date(2024, 11, 29),
                _at(2024, 11, 29, 18, 30),
            ),
            ("0000000002", "B2", "8-K", "2.02", None, date(2024, 12, 2), _at(2024, 12, 2, 12)),
            ("0000000003", "B3", "8-K", "2.02", None, date(2024, 12, 2), _at(2024, 12, 2, 15)),
            ("0000000004", "B4", "8-K", "2.02", None, date(2024, 12, 2), _at(2024, 12, 2, 21)),
            ("0000000005", "B5", "8-K", "2.02", None, date(2024, 12, 7), _at(2024, 12, 7, 15)),
            ("0000000006", "B6", "8-K/A", "2.02", None, date(2024, 12, 2), _at(2024, 12, 2, 15)),
            ("0000000007", "B7", "8-K", "2.02", None, date(1990, 1, 2), _at(1990, 1, 2, 15)),
        )
    )
    calendar = rows(sessions(date(1994, 1, 1), date(2024, 12, 31)))
    found = earnings_announcements.derive(events, calendar)
    assert found.select("accession", "timing", "reaction_date").sort("accession").rows() == [
        ("B1", "after_close", date(2024, 12, 2)),
        ("B2", "before_open", date(2024, 12, 2)),
        ("B3", "during_session", date(2024, 12, 2)),
        ("B4", "after_close", date(2024, 12, 3)),
        ("B5", "non_session", date(2024, 12, 9)),
        ("B7", None, None),
    ]
