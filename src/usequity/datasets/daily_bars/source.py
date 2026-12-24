from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

import polars as pl
from equitylake_core.raw import RawArchive
from equitylake_core.source import Fetcher, FetchError, gather

from usequity.datasets.daily_bars.alpaca import BARS_SCHEMA, AlpacaBars
from usequity.datasets.daily_bars.massive import GroupedDaily, grouped_request
from usequity.datasets.daily_bars.spec import DIVERGENCE
from usequity.sources import alpaca, massive
from usequity.symbols import plain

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


def flags_against(*, close: str = "close") -> pl.Expr:
    """Flags for bars joined to a reference with ``<price>_reference`` columns."""
    off = pl.any_horizontal(
        differs(close if price == "close" else price, f"{price}_reference") for price in _PRICES
    ).fill_null(False)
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
    reference: pl.DataFrame | None = None


def _gaps(period: str, entities: Sequence[str]) -> pl.DataFrame:
    return pl.DataFrame(
        {"period": [period] * len(entities), "entity": list(entities)},
        schema={"period": pl.String, "entity": pl.String},
    )


def fetch_day(
    fetcher: Fetcher,
    day: date,
    known: Sequence[str],
    *,
    stored: set[str],
    verify: bool,
    retry: set[str] | None,
) -> SessionBars:
    """One session from Alpaca, with Massive as evidence of which symbols traded.

    Massive is a :class:`GroupedDaily` gather, or the archived answer when this
    session is already a symbol gap. Alpaca is an :class:`AlpacaBars` gather of
    the symbols still owed. A price the two disagree on is flagged, not changed.
    """
    notes: list[str] = []
    reference = None
    expected = None
    request = grouped_request(day)
    if retry:
        if isinstance(fetcher.archive, RawArchive):
            found = fetcher.archive.latest(massive.NAME, request.key)
            if found is not None:
                try:
                    reference = GroupedDaily().parse(request, found)
                except FetchError:
                    notes.append(f"{day}: cached reference is incomplete")
    if reference is None and verify:
        gathered = gather(fetcher, GroupedDaily(), _gaps(day.isoformat(), [""]))
        if gathered.failed:
            notes.append(f"no second source for {day} ({gathered.failed[0]})")
        elif gathered.rows.is_empty():
            notes.append(f"no second source for {day} (empty response)")
        else:
            reference = gathered.rows
    if reference is not None:
        expected = {symbol for symbol in reference["symbol"] if plain(symbol)}
        if stored - expected:
            notes.append(f"{day}: reference omits {len(stored - expected):,} stored symbols")
            expected = None
            reference = None
    if expected is None:
        # A previous session is useful for collecting provisional bars, never
        # evidence that today's universe is complete.
        notes.append(f"{day}: symbol coverage unverified, full-session discovery pending")
        symbols = retry or {symbol for symbol in known if plain(symbol)}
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
            (pl.col("trade_date") == day) & pl.col("symbol").is_in(wanted)
        )
    except FetchError as exc:
        notes.append(f"{day}: not fetched ({exc})")
        bars = pl.DataFrame(schema=BARS_SCHEMA)
    return SessionBars(_flag(bars, reference), expected, notes, reference)


def recheck(stored: pl.DataFrame, reference: pl.DataFrame) -> pl.DataFrame:
    """Recheck provisional last-sale prices while retaining the official close and other flags."""
    joined = stored.join(
        reference,
        on="symbol",
        how="inner",
        suffix="_reference",
        validate="1:1",
    )
    # Compare like with like: the vendor close is the last sale, not the auction.
    flags = joined.select(flags_against(close="last").alias("checked"))
    revised = (
        pl.col("flags").list.set_difference(pl.lit([DIVERGENCE])).list.concat(pl.col("checked"))
    )
    return (
        joined.hstack(flags)
        .filter(revised != pl.col("flags"))
        .with_columns(flags=revised)
        .select(stored.columns)
    )


def fetch_range(fetcher: Fetcher, symbols: Sequence[str], start: date, end: date) -> pl.DataFrame:
    """The bars of *symbols* from *start* to *end*, from Alpaca alone.

    For history: the second source reaches only two years back, so these
    rows carry no cross-source flag. Asking for a ticker on days it was not
    in use returns nothing for those days, so *symbols* may be a superset.
    """
    wanted = [symbol for symbol in symbols if plain(symbol)]
    return _flag(_fetch(fetcher, wanted, start, end).filter(pl.col("symbol").is_in(wanted)), None)


def _fetch(fetcher: Fetcher, symbols: Sequence[str], start: date, end: date) -> pl.DataFrame:
    """Bars of *symbols* over *start*..*end*. A failed page fails the whole ask."""
    gathered = gather(
        fetcher, AlpacaBars(start, end), _gaps(start.isoformat(), sorted(set(symbols)))
    )
    if gathered.failed:
        raise gathered.failed[0]
    if gathered.rows.is_empty():
        return pl.DataFrame(schema=BARS_SCHEMA)
    return gathered.rows
