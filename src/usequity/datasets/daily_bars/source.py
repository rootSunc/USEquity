from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

import polars as pl
from equitylake_core.raw import RawArchive
from equitylake_core.source import Fetcher, FetchError

from usequity.datasets.daily_bars.alpaca import BARS_SCHEMA, bars_requests, parse_bars
from usequity.datasets.daily_bars.massive import grouped_request, parse_grouped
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


def flags_against() -> pl.Expr:
    """Flags for bars joined to a reference with ``<price>_reference`` columns."""
    off = pl.any_horizontal(differs(price, f"{price}_reference") for price in _PRICES).fill_null(
        False
    )
    return pl.when(off).then(pl.lit([DIVERGENCE])).otherwise(pl.lit([], dtype=pl.List(pl.String)))


def _flag(bars: pl.DataFrame, reference: pl.DataFrame | None) -> pl.DataFrame:
    """Add ``source`` and ``flags``; a price *reference* disagrees with is flagged, not changed."""
    flags = pl.lit([], dtype=pl.List(pl.String))
    if reference is not None:
        bars = bars.join(reference, on="symbol", how="left", suffix="_reference", validate="m:1")
        flags = flags_against()
    return bars.with_columns(source=pl.lit(alpaca.NAME), flags=flags).select(
        *BARS_SCHEMA, "source", "flags"
    )


@dataclass
class SessionBars:
    bars: pl.DataFrame
    expected: set[str] | None
    notes: list[str]


def fetch_day(
    fetcher: Fetcher,
    day: date,
    known: Sequence[str],
    *,
    stored: set[str],
    verify: bool,
    retry: set[str] | None,
) -> SessionBars:
    """Fetch a session from Alpaca, using Massive as evidence of which symbols traded."""
    notes: list[str] = []
    reference = None
    expected = retry
    request = grouped_request(day)
    if retry:
        if isinstance(fetcher.archive, RawArchive):
            found = fetcher.archive.latest(massive.NAME, request.key)
            if found is not None:
                reference = parse_grouped(found)
                # A gap is owed only while the evidence still says the symbol traded.
                expected = retry & set(reference["symbol"])
    elif verify:
        try:
            reference = parse_grouped(fetcher.fetch(request))
        except FetchError as exc:
            notes.append(f"no second source for {day} ({exc})")
        else:
            if not reference.is_empty():
                expected = {symbol for symbol in reference["symbol"] if plain(symbol)}
            else:
                notes.append(f"no second source for {day} (empty response)")
    if reference is not None:
        reference = reference.unique("symbol", keep="last")
    if expected is None:
        symbols = {symbol for symbol in known if plain(symbol)}
        if symbols - stored:
            notes.append(
                f"{day}: asked for the {len(symbols - stored):,} symbols of the last stored session"
            )
    else:
        symbols = expected
    wanted = sorted(symbols - stored)
    if not symbols:
        notes.append(f"{day}: no symbols to ask for")
    try:
        bars = _fetch(fetcher, wanted, day, day).filter(
            (pl.col("date") == day) & pl.col("symbol").is_in(wanted)
        )
    except FetchError as exc:
        notes.append(f"{day}: not fetched ({exc})")
        bars = pl.DataFrame(schema=BARS_SCHEMA)
    return SessionBars(_flag(bars, reference), expected, notes)


def fetch_range(fetcher: Fetcher, symbols: Sequence[str], start: date, end: date) -> pl.DataFrame:
    """The bars of *symbols* from *start* to *end*, from Alpaca alone.

    For history: the second source reaches only two years back, so these
    rows carry no cross-source flag. Asking for a ticker on days it was not
    in use returns nothing for those days, so *symbols* may be a superset.
    """
    wanted = [symbol for symbol in symbols if plain(symbol)]
    return _flag(_fetch(fetcher, wanted, start, end).filter(pl.col("symbol").is_in(wanted)), None)


def _fetch(fetcher: Fetcher, symbols: Sequence[str], start: date, end: date) -> pl.DataFrame:
    pages = [
        parse_bars(body)
        for request in bars_requests(symbols, start, end)
        for _, body in fetcher.pages(request, alpaca.next_page)
    ]
    return pl.concat(pages) if pages else pl.DataFrame(schema=BARS_SCHEMA)
