from __future__ import annotations

from collections.abc import Sequence
from datetime import date

import polars as pl
from equitylake_core.source import Fetcher, FetchError

from usequity.sources import alpaca, massive
from usequity.symbols import plain

#: Flag: the second source's open, high, low or close is not the stored one.
DIVERGENCE = "cross_source_divergence"
_PRICES = ("open", "high", "low", "close")
#: Alpaca cuts prices to four decimals and Massive gives six (0.3999 against
#: 0.399999), so prices within one 0.0001 tick, or one part in 10^8 of a price
#: like BRK.A's, agree. Measured 2026-11-05 to 11-16: 160 to 180 rows a day
#: differed only so; 0 to 4 a day differed more, nearly all in the open.
TICK = 0.0001
RELATIVE = 1e-8


def differs(price: str, reference: str) -> pl.Expr:
    """Whether two prices disagree by more than the precision the vendors give them in."""
    allowed = pl.max_horizontal(pl.lit(TICK), pl.col(reference).abs() * RELATIVE) + 1e-9
    return (pl.col(price) - pl.col(reference)).abs() > allowed


def flags_against(bars: pl.DataFrame, reference: pl.DataFrame) -> pl.Expr:
    """``flags`` for *bars* joined to a *reference* with ``<price>_reference`` columns."""
    off = pl.any_horizontal(differs(price, f"{price}_reference") for price in _PRICES).fill_null(
        False
    )
    return pl.when(off).then(pl.lit([DIVERGENCE])).otherwise(pl.lit([], dtype=pl.List(pl.String)))


def _flag(bars: pl.DataFrame, reference: pl.DataFrame | None) -> pl.DataFrame:
    """Add ``source`` and ``flags``; a price *reference* disagrees with is flagged, not changed."""
    flags = pl.lit([], dtype=pl.List(pl.String))
    if reference is not None:
        bars = bars.join(reference, on="symbol", how="left", suffix="_reference")
        flags = flags_against(bars, reference)
    return bars.with_columns(source=pl.lit(alpaca.NAME), flags=flags).select(
        *alpaca.BARS_SCHEMA, "source", "flags"
    )


def fetch_day(
    fetcher: Fetcher, day: date, known: Sequence[str] = (), *, verify: bool | None = None
) -> tuple[pl.DataFrame, list[str]]:
    """The bars of session *day*, and what there is to say about how they were got.

    Which symbols traded comes from Massive's one-request view of the day;
    when that is not to be had, *known* (the symbols of an earlier session)
    stands in and a symbol listed since is missed until the day is fetched
    again. The bars themselves are Alpaca's. *verify* says whether to ask
    Massive; left out, it is asked when the fetcher may ask it.
    """
    notes: list[str] = []
    reference = None
    if verify is None:
        verify = massive.NAME in fetcher.policies
    if verify:
        try:
            reference = massive.parse_grouped(fetcher.fetch(massive.grouped_request(day)))
        except FetchError as exc:
            notes.append(f"no second source for {day} ({exc})")
    if reference is not None and reference.height:
        symbols = [symbol for symbol in reference["symbol"].to_list() if plain(symbol)]
    else:
        reference = None
        symbols = [symbol for symbol in known if plain(symbol)]
        if symbols:
            notes.append(
                f"{day}: asked for the {len(symbols):,} symbols of the last stored session"
            )
    if not symbols:
        notes.append(f"{day}: no symbols to ask for")
        return _flag(pl.DataFrame(schema=alpaca.BARS_SCHEMA), None), notes
    pages = [
        alpaca.parse_bars(body)
        for request in alpaca.bars_requests(symbols, day, day)
        for _, body in fetcher.pages(request, alpaca.next_page)
    ]
    return _flag(pl.concat(pages), reference), notes


def fetch_range(fetcher: Fetcher, symbols: Sequence[str], start: date, end: date) -> pl.DataFrame:
    """The bars of *symbols* from *start* to *end*, from Alpaca alone.

    For history: the second source reaches only two years back, so these
    rows carry no cross-source flag. Asking for a ticker on days it was not
    in use returns nothing for those days, so *symbols* may be a superset.
    """
    wanted = [symbol for symbol in symbols if plain(symbol)]
    pages = [
        alpaca.parse_bars(body)
        for request in alpaca.bars_requests(wanted, start, end)
        for _, body in fetcher.pages(request, alpaca.next_page)
    ]
    return _flag(pl.concat(pages) if pages else pl.DataFrame(schema=alpaca.BARS_SCHEMA), None)
