"""Reading by security: a ticker is resolved to its security, and rows are told whose they are.

Facts are stored under the ticker of their day. ``security_attributes`` says
which security that ticker was then; the core reads ticker datasets by
security through it (:data:`usequity.intervals.IDENTITY`). What is left here
is the US part: whose a row is when no interval covers it, and which SEC
registrant a ticker names.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

import polars as pl

from usequity.intervals import SPAN
from usequity.intervals import attach as attach

_NEVER = date(9999, 12, 31)

#: Whose a row with ``security_id`` and ``symbol`` is: its security, or, when no
#: interval covers it, the ticker itself, apart from any security that used the ticker.
OWNER: pl.Expr = pl.coalesce(pl.col("security_id"), pl.lit("ticker:") + pl.col("symbol"))


# In positional order for ciks_for, including the fallback issuer directory.
ISSUER_INPUTS = ("security_attributes", "securities", "issuers")


def ciks_for(
    attributes: pl.DataFrame,
    securities: pl.DataFrame,
    issuers: pl.DataFrame,
    symbols: Sequence[str],
    as_of: date | None = None,
) -> list[str]:
    """The SEC registrants *symbols* name: through each ticker's security, else SEC's ticker list.

    GOOG and GOOGL both name Alphabet's one CIK.
    """
    end = pl.col("end_date").fill_null(_NEVER)
    found: list[str] = []
    for symbol in dict.fromkeys(symbols):
        rows = attributes.filter(pl.col("symbol") == symbol)
        known = not rows.is_empty()
        if as_of is not None:
            rows = rows.filter(SPAN.covers(as_of))
        else:
            rows = rows.sort(end, "start_date").tail(1)
        ciks = (
            securities.filter(pl.col("security_id").is_in(rows["security_id"].to_list()))["cik"]
            .drop_nulls()
            .to_list()
        )
        # The SEC directory names today's registrant. It cannot answer a historical
        # query for a known ticker that was unused or had a different holder.
        if not ciks and (as_of is None or not known) and "tickers" in issuers.columns:
            ciks = issuers.filter(pl.col("tickers").list.contains(symbol))["cik"].to_list()
        found.extend(ciks)
    return list(dict.fromkeys(found))
