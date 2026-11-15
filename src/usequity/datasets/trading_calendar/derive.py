from __future__ import annotations

from datetime import date

import polars as pl

from usequity.calendar import FIRST_DAY, sessions


def derive(today: date) -> pl.DataFrame:
    """Every session from 2016 through the end of the year after *today*.

    Holidays are computed, so the far end is known a year ahead; a closure
    declared at short notice reaches the lake with the release that lists it.
    """
    found = sessions(FIRST_DAY, date(today.year + 1, 12, 31))
    return pl.DataFrame(
        {
            "date": [session.day for session in found],
            "open_at": [session.open_at for session in found],
            "close_at": [session.close_at for session in found],
            "early_close": [session.early_close for session in found],
        },
        schema={
            "date": pl.Date,
            "open_at": pl.Datetime("us", "UTC"),
            "close_at": pl.Datetime("us", "UTC"),
            "early_close": pl.Boolean,
        },
    )
