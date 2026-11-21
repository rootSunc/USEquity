from __future__ import annotations

from collections.abc import Callable
from datetime import date

import polars as pl
from equitylake_core.source import Fetcher

from usequity.datasets.securities.build import Rename, Ticker, build
from usequity.sources import alpaca, massive

#: Alpaca has no name change before this.
FIRST_NAME_CHANGE = date(2010, 1, 1)

SECURITIES_SCHEMA = {
    "security_id": pl.String,
    "symbol": pl.String,
    "name": pl.String,
    "type": pl.String,
    "exchange": pl.String,
    "cik": pl.String,
    "figi": pl.String,
    "share_class_figi": pl.String,
    "active": pl.Boolean,
    "delisted": pl.Date,
    "source": pl.String,
}
HISTORY_SCHEMA = {
    "symbol": pl.String,
    "start_date": pl.Date,
    "end_date": pl.Date,
    "security_id": pl.String,
    "basis": pl.String,
}


def ticker(record: dict) -> Ticker:
    """A record of Massive's reference list."""
    delisted = record.get("delisted_utc")
    return Ticker(
        symbol=record["ticker"],
        name=record.get("name"),
        type=record.get("type"),
        exchange=record.get("primary_exchange"),
        cik=record.get("cik"),
        figi=record.get("composite_figi"),
        share_class_figi=record.get("share_class_figi"),
        active=bool(record.get("active")),
        delisted=date.fromisoformat(delisted[:10]) if delisted else None,
    )


def rename(record: dict) -> Rename:
    """A name change as Alpaca reports it."""
    return Rename(
        record["old_symbol"], record["new_symbol"], date.fromisoformat(record["process_date"])
    )


def fetch(
    fetcher: Fetcher,
    today: date,
    previous: pl.DataFrame,
    *,
    renames: bool | None = None,
    traded: Callable[[list[str]], Callable[[str, date, date], bool]] | None = None,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """``securities`` and ``symbol_history`` from the full reference list and every name change.

    About forty paced requests to Massive, a few minutes on the free plan.
    *renames* says whether to ask Alpaca for name changes; left out, it is
    asked when the fetcher may ask it.
    """
    if renames is None:
        renames = alpaca.NAME in fetcher.policies
    tickers = [
        ticker(record)
        for active in (True, False)
        for _, body in fetcher.pages(massive.tickers_request(active), massive.next_tickers_page)
        for record in massive.parse_tickers(body)
    ]
    changes = (
        [
            rename(record)
            for _, body in fetcher.pages(
                alpaca.name_changes_request(FIRST_NAME_CHANGE, today), alpaca.next_page
            )
            for record in alpaca.parse_name_changes(body)
        ]
        if renames
        else []
    )
    stored = [
        (row["symbol"], row["start_date"], row["end_date"], row["security_id"])
        for row in previous.iter_rows(named=True)
    ]
    evidence = traded([change.old for change in changes]) if traded is not None else None
    securities, history = build(tickers, changes, stored, evidence)
    return (
        pl.DataFrame(securities, schema=SECURITIES_SCHEMA),
        pl.DataFrame(history, schema=HISTORY_SCHEMA),
    )


def traded_in(lake, symbols) -> Callable[[str, date, date], bool]:
    """Whether a ticker has stored bars between two days: evidence for :func:`settle_repeats`.

    The bars of *symbols* (the tickers changes start from) are read once.
    """
    from equitylake_core.lake import Lake

    rows = Lake.load(
        lake,
        "daily_bars",
        where=pl.col("symbol").is_in(sorted(set(symbols))),
        columns=["symbol", "date"],
    )
    days: dict[str, list[date]] = {}
    for symbol, day in rows.select("symbol", "date").iter_rows():
        days.setdefault(symbol, []).append(day)

    def traded(symbol: str, first: date, last: date) -> bool:
        return any(first <= day <= last for day in days.get(symbol, ()))

    return traded
