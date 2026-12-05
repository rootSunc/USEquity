"""Reading by security: a ticker is resolved to its security, and rows are told whose they are.

Facts are stored under the ticker of their day. ``symbol_history`` says which
security that ticker was then, so a security's rows are found through every
ticker it had, and a ticker's rows are split between the securities that
used it.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

import polars as pl

_NEVER = date(9999, 12, 31)

#: Whose a row with ``security_id`` and ``symbol`` is: its security, or, when no
#: interval covers it, the ticker itself, apart from any security that used the ticker.
OWNER: pl.Expr = pl.coalesce(pl.col("security_id"), pl.lit("ticker:") + pl.col("symbol"))


def intervals_for(
    history: pl.DataFrame, symbols: Sequence[str], as_of: date | None = None
) -> pl.DataFrame:
    """Every (symbol, start, end) of the securities *symbols* name.

    A symbol names the security it meant on *as_of*; without a date, the one
    that holds it now or held it last. One the history does not know names
    itself, for all time.
    """
    end = pl.col("end_date").fill_null(_NEVER)
    found, unknown = [], []
    for symbol in dict.fromkeys(symbols):
        rows = history.filter(pl.col("symbol") == symbol)
        if rows.is_empty():
            unknown.append(symbol)
            continue
        if as_of is not None:
            rows = rows.filter((pl.col("start_date") <= as_of) & (end >= as_of))
        else:
            rows = rows.sort(end, "start_date").tail(1)
        found.extend(rows["security_id"].to_list())
    spans = history.filter(pl.col("security_id").is_in(found)).select(
        "symbol", "start_date", "end_date"
    )
    if unknown:
        spans = pl.concat(
            [
                spans,
                pl.DataFrame(
                    {"symbol": unknown, "start_date": None, "end_date": None},
                    schema=spans.schema,
                ),
            ]
        )
    return spans


def within(frame: pl.DataFrame, spans: pl.DataFrame, time: str) -> pl.DataFrame:
    """The rows of *frame* whose symbol and day fall in one of *spans*."""
    kept = frame.join(spans.unique(), on="symbol", how="inner").filter(
        (pl.col("start_date").is_null() | (pl.col(time) >= pl.col("start_date")))
        & (pl.col("end_date").is_null() | (pl.col(time) <= pl.col("end_date")))
    )
    return kept.select(frame.columns).unique(maintain_order=True)


def attach(frame: pl.DataFrame, history: pl.DataFrame, time: str) -> pl.DataFrame:
    """*frame* with a ``security_id`` column: NULL where no interval covers the row."""
    indexed = frame.with_row_index("_row")
    matched = (
        indexed.select("_row", "symbol", time)
        .join(history, on="symbol", how="inner")
        .filter(
            (pl.col(time) >= pl.col("start_date"))
            & (pl.col("end_date").is_null() | (pl.col(time) <= pl.col("end_date")))
        )
        .unique("_row", keep="first", maintain_order=True)
        .select("_row", "security_id")
    )
    return indexed.join(matched, on="_row", how="left").drop("_row")


def ciks_for(
    history: pl.DataFrame,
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
        rows = history.filter(pl.col("symbol") == symbol)
        known = not rows.is_empty()
        if as_of is not None:
            rows = rows.filter((pl.col("start_date") <= as_of) & (end >= as_of))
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
