"""``usequity.quote`` and friends: current US prices in one call, never stored.

    import usequity

    usequity.quote("AAPL")                                 # one stock
    usequity.quote(["aapl", "BRK-B", "Alphabet Inc."])     # any spelling, names too
    usequity.realtime.market(board="nasdaq", sort="pct_change", top=20)
    for frame in usequity.watch(["AAPL", "MSFT"], interval=5):
        ...                                                # only the rows that moved
    usequity.intraday("AAPL")                              # the session's minute line
    usequity.bars("AAPL", start="2026-01-01", adjust="qfq", include_now=True)  # lake + today

Quotes come in the columns of :func:`equitylake_core.realtime.quote_schema`,
plus ``security_id`` when a lake is there; minute lines in those of
``intraday_schema``. The ``*_with_receipt`` forms return the frame with its
receipt: which source answered, which symbols none did and why, how exact each
column is, and whether the session was live.

The sources are Alpaca's two free feeds (:mod:`.alpaca`): during a live
session the last price is IEX's, in real time, and the rest of the quote is
left to the lake (the previous close, the name, the market value); the full
consolidated quote is 15 minutes behind (``source="alpaca_delayed"``) and is
the default once nothing moves. Both need Alpaca credentials, as the daily
bars do. Nothing here writes to the lake.

The module functions share one :class:`Client` per lake, opened on first use
and closed at exit.
"""

from __future__ import annotations

import atexit
import threading
from collections.abc import Callable, Iterator, Sequence
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import polars as pl
from equitylake_core.realtime import Limits, RealtimeClient, RealtimeResult
from equitylake_core.source import Fetcher

from usequity import config as settings
from usequity.realtime.alpaca import DELAYED, LIVE, AlpacaQuoteSource
from usequity.realtime.market import USMarket
from usequity.sources import alpaca

__all__ = [
    "ORDER",
    "Client",
    "bars",
    "intraday",
    "intraday_with_receipt",
    "market",
    "market_with_receipt",
    "quote",
    "quote_with_receipt",
    "watch",
]

Symbols = str | Sequence[str]

#: The sources in the order a client prefers them: live IEX while it covers, then the tape.
ORDER = (LIVE, DELAYED)

#: The catalog every lake has: a directory without it is no lake.
_MANIFEST = "catalog.sqlite"


def lake_for(root) -> Path | None:
    """The lake directory to enrich from: *root* or the default, if a lake is there."""
    if root is False:
        return None
    from usequity import lake_root

    path = lake_root(root)
    if (path / _MANIFEST).is_file():
        return path
    if root is not None:
        raise ValueError(f"no lake at {path}: make one with `useq init`")
    return None


def _fetcher(root: Path | None, names: Sequence[str]) -> Fetcher:
    from usequity import access

    policy = access.policies(root).get(alpaca.NAME)
    if policy is None:
        state = next(s for s in access.source_states(root) if s.name == alpaca.NAME)
        raise ValueError(f"realtime quotes come from Alpaca, which is not usable: {state.reason}")
    # One policy under both names: the two feeds share Alpaca's pace with the daily runs.
    return Fetcher(
        {name: replace(policy, timeout=10.0, attempts=2) for name in names},
        pacing=settings.pacing_path(),
    )


class Client:
    """Realtime quotes over Alpaca's feeds; close it, or use it in a ``with``.

    *root* is the lake directory; by default the one ``open_lake()`` uses, and
    no lake at all when there is none (``root=False`` asks for none).
    *sources* names the feeds in the order to prefer them.
    """

    def __init__(
        self,
        root: str | Path | bool | None = None,
        *,
        sources: Sequence[str] = ORDER,
        limits: Limits | None = None,
        fetcher: Fetcher | None = None,
        clock: Callable[[], datetime] | None = None,
    ):
        unknown = sorted(set(sources) - set(ORDER))
        if unknown or not sources:
            raise ValueError(f"unknown realtime sources {unknown}; known: {list(ORDER)}")
        self.root = lake_for(root)
        self._market = USMarket(self.root)
        options = {} if clock is None else {"clock": clock}
        built = [AlpacaQuoteSource(name, **options) for name in sources]
        self.fetcher = fetcher or _fetcher(self.root, sources)
        self._client = RealtimeClient(self._market, built, self.fetcher, limits=limits, **options)

    def quote(self, symbols: Symbols, *, source: str = "auto") -> pl.DataFrame:
        """The current quote of each symbol, in the order asked."""
        return self.quote_with_receipt(symbols, source=source).frame

    def quote_with_receipt(self, symbols: Symbols, *, source: str = "auto") -> RealtimeResult:
        return self._client.quote(symbols, source=source)

    def market(
        self,
        *,
        board: str | None = None,
        sort: str | None = None,
        descending: bool = True,
        top: int | None = None,
        where: pl.Expr | None = None,
        source: str = "auto",
    ) -> pl.DataFrame:
        """Every listed security on *board* (``all`` common stocks, ``nasdaq``, ``nyse``,
        ``amex``, ``etf``), filtered, sorted and cut to *top*. Needs a lake."""
        return self.market_with_receipt(
            board=board, sort=sort, descending=descending, top=top, where=where, source=source
        ).frame

    def market_with_receipt(
        self,
        *,
        board: str | None = None,
        sort: str | None = None,
        descending: bool = True,
        top: int | None = None,
        where: pl.Expr | None = None,
        source: str = "auto",
    ) -> RealtimeResult:
        return self._client.market(
            board=board, sort=sort, descending=descending, top=top, where=where, source=source
        )

    def intraday(self, symbol: str, *, source: str = "auto") -> pl.DataFrame:
        """The session's minute line, 04:00 to 20:00, each bar labelled by the minute it ends."""
        return self.intraday_with_receipt(symbol, source=source).frame

    def intraday_with_receipt(self, symbol: str, *, source: str = "auto") -> RealtimeResult:
        return self._client.intraday(symbol, source=source)

    def bars(
        self,
        symbols: Symbols,
        *,
        start=None,
        end=None,
        adjust: str | None = None,
        include_now: bool = False,
    ) -> pl.DataFrame:
        """The lake's daily bars of *symbols*; with *include_now*, the live session's too.

        See :mod:`usequity.realtime.bars` for how the live bar is made and adjusted.
        """
        from usequity.realtime.bars import bars

        return bars(self, symbols, start=start, end=end, adjust=adjust, include_now=include_now)

    def watch(
        self,
        symbols: Symbols,
        *,
        interval: float | None = None,
        until: datetime | None = None,
        rounds: int | None = None,
        source: str = "auto",
        on_change: Callable[[pl.DataFrame], object] | None = None,
    ) -> Iterator[pl.DataFrame] | None:
        """Quotes every *interval* seconds (3 at least): all rows first, then the ones that moved.

        Ends at *until*, after *rounds*, or when the session stops being live.
        With *on_change*, calls it with each frame and returns when the watch
        ends; without, returns an iterator of frames.
        """
        rounds_of = self._client.watch(
            symbols, interval=interval, until=until, rounds=rounds, source=source
        )
        frames = (result.frame for result in rounds_of)
        if on_change is None:
            return frames
        for frame in frames:
            on_change(frame)
        return None

    def close(self) -> None:
        """Nothing is held open between calls; kept so a ``with`` reads as it does in CNEquity."""

    def __enter__(self) -> Client:
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()


_shared: dict[tuple, Client] = {}
_lock = threading.Lock()


def _key(root) -> tuple:
    if root is None or root is False:
        return (root,)
    return ("path", str(Path(root).expanduser().resolve()))


def _shared_client(root) -> Client:
    key = _key(root)
    with _lock:
        client = _shared.get(key)
        if client is None:
            client = _shared[key] = Client(root)
        return client


@atexit.register
def _close_shared() -> None:
    with _lock:
        clients = list(_shared.values())
        _shared.clear()
    for client in clients:
        client.close()


def quote(symbols: Symbols, *, source: str = "auto", root=None) -> pl.DataFrame:
    """The current quote of each symbol, in the order asked (see the module docstring)."""
    return _shared_client(root).quote(symbols, source=source)


def quote_with_receipt(symbols: Symbols, *, source: str = "auto", root=None) -> RealtimeResult:
    return _shared_client(root).quote_with_receipt(symbols, source=source)


def market(
    *,
    board: str | None = None,
    sort: str | None = None,
    descending: bool = True,
    top: int | None = None,
    where: pl.Expr | None = None,
    source: str = "auto",
    root=None,
) -> pl.DataFrame:
    """A whole board's quotes, filtered, sorted and cut (see :meth:`Client.market`)."""
    return _shared_client(root).market(
        board=board, sort=sort, descending=descending, top=top, where=where, source=source
    )


def market_with_receipt(
    *,
    board: str | None = None,
    sort: str | None = None,
    descending: bool = True,
    top: int | None = None,
    where: pl.Expr | None = None,
    source: str = "auto",
    root=None,
) -> RealtimeResult:
    return _shared_client(root).market_with_receipt(
        board=board, sort=sort, descending=descending, top=top, where=where, source=source
    )


def bars(
    symbols: Symbols,
    *,
    start=None,
    end=None,
    adjust: str | None = None,
    include_now: bool = False,
    root=None,
) -> pl.DataFrame:
    """The lake's daily bars, with the live session's (see :meth:`Client.bars`).

    Without *include_now* the read stays in the lake and does not ask Alpaca.
    """
    if include_now:
        return _shared_client(root).bars(
            symbols, start=start, end=end, adjust=adjust, include_now=True
        )
    path = lake_for(root)
    if path is None:
        raise ValueError("bars() reads the lake's daily bars; no lake was found (`useq init`)")
    from usequity import open_lake

    queries = [symbols] if isinstance(symbols, str) else list(symbols)
    resolved = list(dict.fromkeys(USMarket(path).resolve(queries)))
    history = open_lake(path).load(
        "daily_bars", start=start, end=end, adjust=adjust, symbols=resolved
    )
    return history.with_columns(origin=pl.lit("lake")).sort(
        "symbol", "trade_date", maintain_order=True
    )


def intraday(symbol: str, *, source: str = "auto", root=None) -> pl.DataFrame:
    """The session's minute line (see :meth:`Client.intraday`)."""
    return _shared_client(root).intraday(symbol, source=source)


def intraday_with_receipt(symbol: str, *, source: str = "auto", root=None) -> RealtimeResult:
    return _shared_client(root).intraday_with_receipt(symbol, source=source)


def watch(
    symbols: Symbols,
    *,
    interval: float | None = None,
    until: datetime | None = None,
    rounds: int | None = None,
    source: str = "auto",
    on_change: Callable[[pl.DataFrame], object] | None = None,
    root=None,
) -> Iterator[pl.DataFrame] | None:
    """Quotes every *interval* seconds; see :meth:`Client.watch`."""
    return _shared_client(root).watch(
        symbols, interval=interval, until=until, rounds=rounds, source=source, on_change=on_change
    )
