"""Rows of the trading calendar. The step chooses which sessions; this only tables them."""

from __future__ import annotations

from collections.abc import Sequence

import polars as pl


def rows(sessions: Sequence[object]) -> pl.DataFrame:
    """One row per session: ``trade_date``, ``open_at``, ``close_at``, ``early_close``.

    Each session has ``day``, ``open_at``, ``close_at`` and ``early_close``,
    as :class:`usequity.calendar.Session` does. This module does not ask the
    calendar which days those are.
    """
    return pl.DataFrame(
        {
            "trade_date": [session.day for session in sessions],
            "open_at": [session.open_at for session in sessions],
            "close_at": [session.close_at for session in sessions],
            "early_close": [session.early_close for session in sessions],
        },
        schema={
            "trade_date": pl.Date,
            "open_at": pl.Datetime("us", "UTC"),
            "close_at": pl.Datetime("us", "UTC"),
            "early_close": pl.Boolean,
        },
    )
