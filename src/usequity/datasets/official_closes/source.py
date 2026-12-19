"""The official close of a session, picked from the closing prints on the consolidated tape.

Two kinds of print carry it:

* ``6``, a closing auction's cross. Every exchange that runs a closing
  auction prints one, so a Nasdaq-listed stock also has NYSE Arca's or
  Cboe's cross of a few shares; the listing exchange's is by far the
  largest (SPY on 2019-03-21: 1,596,286 shares on Arca, 37,944 on Nasdaq).
* ``M``, a market center's official close, in Alpaca's data from
  2021-06-10. Each venue prints its own; the listing venue's is the official
  one. For a security with no auction it is the only closing print.

The official close is the listing venue's ``M`` print, else the largest
cross. The listing venue is the cross's venue when there is a cross (it
follows a security that moved exchange), else the one its current listing
maps to. Measured on 2026-11-13: an official close for 12,080 of 12,218
securities; where an auction ran, the ``M`` print equals the cross for 93%;
where they differ the cross was an odd lot in a sub-penny stock. On
2019-03-21 (no ``M`` prints yet): a cross for 5,884 of 8,389.

Prints come at the close and up to 192 seconds after it (NYSE's crosses), so
a session is read over ``WINDOW``, whole: another venue's small cross often
comes first (GE on 2019-03-21: Nasdaq crossed 540 shares at 16:00:00.3, NYSE
2,547,495 at 16:00:40), and a security that changed exchange (EGHT, NYSE
then, Nasdaq now) cannot be judged by today's listing, only by the size of
the cross. Some 7 requests a session in 2019, 40 in 2026.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime, timedelta

import polars as pl
from equitylake_core.source import Fetcher, gather

from usequity.datasets.official_closes.alpaca import PRINTS_SCHEMA, ClosingPrints

WINDOW = timedelta(minutes=5)
#: The venue codes of a listing exchange (Nasdaq's moved from T to Q in the data).
LISTING_VENUES = {
    "XNAS": ("Q", "T"),
    "XNYS": ("N",),
    "ARCX": ("P",),
    "XASE": ("A",),
    "BATS": ("Z",),
}

SCHEMA = {
    "trade_date": pl.Date,
    "symbol": pl.String,
    "price": pl.Float64,
    "basis": pl.String,
    "venue": pl.String,
    "size": pl.Float64,
    "at": pl.Datetime("us", "UTC"),
}


def select(prints: pl.DataFrame, listing: dict[str, str | None], day: date) -> pl.DataFrame:
    """One official close per symbol in *prints* that has one (``SCHEMA`` without source).

    *listing* maps a symbol to its listing exchange's MIC (``XNYS``, ...).
    """
    if prints.is_empty():
        return pl.DataFrame(schema=SCHEMA)
    is_cross = pl.col("conditions").list.contains("6")
    is_official = pl.col("conditions").list.contains("M")
    crosses = (
        prints.filter(is_cross)
        .sort("size", "at", descending=[True, False])
        .unique("symbol", keep="first", maintain_order=True)
    )
    cross_venue = dict(crosses.select("symbol", "venue").iter_rows())
    venues = {
        symbol: (
            (cross_venue[symbol],) if symbol in cross_venue else LISTING_VENUES.get(mic or "", ())
        )
        for symbol, mic in {**{s: None for s in prints["symbol"].unique()}, **listing}.items()
    }
    allowed = pl.DataFrame(
        [(symbol, venue) for symbol, codes in venues.items() for venue in codes],
        schema={"symbol": pl.String, "venue": pl.String},
        orient="row",
    )
    officials = (
        prints.filter(is_official)
        .join(allowed, on=["symbol", "venue"], how="inner")
        .sort("at")
        .unique("symbol", keep="last", maintain_order=True)
    )
    chosen = pl.concat(
        [
            officials.select(
                "symbol",
                "price",
                pl.lit("official_close").alias("basis"),
                "venue",
                pl.lit(None, dtype=pl.Float64).alias("size"),
                "at",
            ),
            crosses.join(officials.select("symbol"), on="symbol", how="anti").select(
                "symbol", "price", pl.lit("closing_auction").alias("basis"), "venue", "size", "at"
            ),
        ]
    )
    return (
        chosen.with_columns(trade_date=pl.lit(day)).select(list(SCHEMA)).cast(SCHEMA).sort("symbol")
    )


def _gaps(period: str, entities: Sequence[str]) -> pl.DataFrame:
    return pl.DataFrame(
        {"period": [period] * len(entities), "entity": list(entities)},
        schema={"period": pl.String, "entity": pl.String},
    )


def fetch_session(
    fetcher: Fetcher,
    day: date,
    close_at: datetime,
    symbols: Sequence[str],
    listing: dict[str, str | None],
    *,
    archive: bool = False,
) -> pl.DataFrame:
    """The official closes of session *day* for *symbols*, from Alpaca's trades.

    A failed page fails the session. Prints are read with :class:`ClosingPrints`;
    which print is the official close is :func:`select`, after both pages are in.
    """
    gathered = gather(
        fetcher,
        ClosingPrints(close_at, close_at + WINDOW, archive=archive),
        _gaps(day.isoformat(), list(symbols)),
    )
    if gathered.failed:
        raise gathered.failed[0]
    prints = gathered.rows
    if prints.is_empty():
        prints = pl.DataFrame(schema=PRINTS_SCHEMA)
    return select(prints, listing, day)


def listing_on(history: pl.DataFrame, securities: pl.DataFrame, day: date) -> dict[str, str | None]:
    """Each ticker's listing exchange on *day*: through the security it meant then."""
    held = history.filter(
        (pl.col("start_date").is_null() | (pl.col("start_date") <= day))
        & (pl.col("end_date").is_null() | (pl.col("end_date") >= day))
    ).select("symbol", "security_id")
    found = held.join(securities.select("security_id", "exchange"), on="security_id", how="left")
    return dict(found.select("symbol", "exchange").iter_rows())
