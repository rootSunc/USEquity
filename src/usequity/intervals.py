"""Pure joins of a frame onto ticker intervals. No lake and no market calendar."""

from __future__ import annotations

import polars as pl
from equitylake_core.intervals import Identity, Interval

#: The identity of a US lake: ``security_attributes`` says which security a ticker meant.
IDENTITY = Identity("security_attributes", skip=("line", "when_issued"))
#: Its intervals: ``start_date`` to ``end_date``; an empty start is not known.
SPAN = Interval(over=("symbol",))


def attach(frame: pl.DataFrame, history: pl.DataFrame, time: str) -> pl.DataFrame:
    """*frame* with a ``security_id`` column: NULL where no interval covers the row."""
    return IDENTITY.attach(frame, history, SPAN, time)
