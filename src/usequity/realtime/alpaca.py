"""Alpaca snapshots and minute bars as realtime sources: one live, one 15 minutes behind.

Alpaca's free plan gives two views of the market, and each is right about
different columns. Measured on 2026-12-18 over the 1,500 most traded symbols:

* ``iex``: real time, but one venue. Its day's close equals the official close
  for 29% of symbols, and its volume is a median 3.1% of the consolidated
  volume. Only the last trade and its time are worth taking from it.
* ``delayed_sip``: the consolidated tape, 15 minutes behind (recent SIP is
  refused: "subscription does not permit querying recent SIP data"). Its day
  bar's close equals the official close for 99.7% of symbols, its previous
  close for 99.6%, and its volume is the full volume.

So :class:`AlpacaQuoteSource` comes in two: ``alpaca`` (IEX) gives the live
last price and nothing else, and is asked only while a session is live;
``alpaca_delayed`` (SIP) gives the whole quote, and answers when the market is
not live, or when asked by name. A delayed last price is marked stale during
the regular session, by the core's ``stale_after`` rule on ``quote_time``.

Snapshot (``/v2/stocks/snapshots``): ``latestTrade`` (``p`` price, ``t``
time), ``dailyBar`` and ``prevDailyBar`` (``o h l c v vw``, ``t`` the day at
05:00 UTC), ``latestQuote`` and ``minuteBar``. Day bars cover the regular
session only: the IEX close of SPY on 2026-12-18 was 727.31 while its latest
trade, after hours, was 727.18; the day bar's close is kept as ``session_close``
(the regular session's latest price, its close once it ends). A symbol Alpaca does not know is left out.
The previous close is handed over as ``vendor_prev_close``, not ``prev_close``:
Alpaca does not adjust it for a split that day (COOT's 1-for-80 on 2026-12-18
read as +10,165%), so the market decides the previous close
(:meth:`usequity.realtime.market.USMarket.enrich`).
Minute bars (``/v2/stocks/bars``) are stamped with the minute they begin;
here they are labelled by the minute they end, as CNEquity's are.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import polars as pl
from equitylake_core.realtime import Session
from equitylake_core.source import FetchError, Request

from usequity.calendar import EASTERN
from usequity.realtime.market import PRE_MARKET, session_at

SNAPSHOTS_URL = "https://data.alpaca.markets/v2/stocks/snapshots"
BARS_URL = "https://data.alpaca.markets/v2/stocks/bars"
#: Symbols per snapshot request: 500 answered in full on 2026-12-19.
BATCH_SIZE = 500
#: How far behind the free plan keeps SIP, with a minute's margin.
SIP_DELAY = timedelta(minutes=16)
#: Minutes in a session with its extended hours (04:00-20:00): one page holds them.
PAGE_ROWS = 10000

LIVE = "alpaca"
DELAYED = "alpaca_delayed"
FEEDS = {LIVE: "iex", DELAYED: "delayed_sip"}
BAR_FEEDS = {LIVE: "iex", DELAYED: "sip"}


def _instant(text: str | None) -> datetime | None:
    """An RFC 3339 time with up to nanoseconds, in UTC; ``None`` for none."""
    if not text:
        return None
    stamp, _, _rest = text.rstrip("Z").partition(".")
    fraction = (_rest + "000000")[:6]
    return datetime.fromisoformat(f"{stamp}.{fraction}+00:00")


def _day(bar: Mapping[str, Any] | None):
    """The New York date a day bar is for."""
    instant = _instant((bar or {}).get("t"))
    return None if instant is None else instant.astimezone(EASTERN).date()


class AlpacaQuoteSource:
    """Quotes and minute lines from one of Alpaca's two free feeds (see the module docstring)."""

    capabilities = frozenset({"quote", "intraday"})

    def __init__(
        self,
        name: str = LIVE,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        session: Callable[[datetime], Session] = session_at,
    ):
        if name not in FEEDS:
            raise ValueError(f"unknown Alpaca feed {name!r}; known: {', '.join(FEEDS)}")
        self.name = name
        self._clock, self._session = clock, session
        live = name == LIVE
        #: IEX is one venue: its prices are that venue's trades, not the market's.
        self.precision: Mapping[str, str] = (
            {"last": "iex", "price": "iex", "avg_price": "iex", "volume": "iex", "amount": "iex"}
            if live
            else {"last": "15min", "price": "15min", "session_close": "15min", "amount": "vwap"}
        )

    def covers(self, kind: str, symbol: str) -> bool:
        if kind not in self.capabilities:
            return False
        # IEX only for a moving price; once nothing moves, the full tape is as current.
        return self.name != LIVE or self._session(self._clock()).live

    def requests(
        self, kind: str, symbols: Sequence[str], options: Mapping[str, Any]
    ) -> list[Request]:
        if kind == "intraday":
            return [self._minutes(symbol) for symbol in symbols]
        out = []
        for start in range(0, len(symbols), BATCH_SIZE):
            batch = list(symbols[start : start + BATCH_SIZE])
            out.append(
                Request(
                    self.name,
                    f"realtime_snapshots:{batch[0]}+{len(batch)}",
                    SNAPSHOTS_URL,
                    (("symbols", ",".join(batch)), ("feed", FEEDS[self.name])),
                    archive=False,
                    cells=tuple((kind, symbol) for symbol in batch),
                )
            )
        return out

    def _minutes(self, symbol: str) -> Request:
        now = self._clock()
        day = self._session(now).date
        start = datetime.combine(day, PRE_MARKET, EASTERN).astimezone(UTC)
        end = start + timedelta(hours=16)
        if self.name == DELAYED:
            end = max(start, min(end, now - SIP_DELAY))
        return Request(
            self.name,
            f"realtime_minutes:{symbol}:{day.isoformat()}",
            BARS_URL,
            (
                ("symbols", symbol),
                ("timeframe", "1Min"),
                ("start", start.strftime("%Y-%m-%dT%H:%M:%SZ")),
                ("end", end.strftime("%Y-%m-%dT%H:%M:%SZ")),
                ("feed", BAR_FEEDS[self.name]),
                ("limit", str(PAGE_ROWS)),
            ),
            archive=False,
            cells=(("intraday", symbol),),
        )

    def following(self, kind: str, request: Request, body: bytes, earlier) -> Request | None:
        if kind != "intraday":
            return None
        token = json.loads(body).get("next_page_token")
        if not token:
            return None
        page = int(request.key.partition("#")[2] or 1) + 1
        return replace(request, key=f"{request.key.split('#')[0]}#{page}").with_params(
            page_token=token
        )

    def parse(self, kind: str, request: Request, body: bytes, session: Session) -> pl.DataFrame:
        try:
            answer = json.loads(body)
        except ValueError as exc:
            raise FetchError(request, f"Alpaca sent no JSON: {body[:80]!r}") from exc
        if not isinstance(answer, dict):
            raise FetchError(request, f"unexpected Alpaca answer: {body[:80]!r}")
        if kind == "intraday":
            return self._parse_minutes(answer, session)
        rows = [
            self._quote_row(symbol, snapshot, session)
            for symbol, snapshot in answer.items()
            if isinstance(snapshot, dict)
        ]
        return pl.DataFrame(rows, infer_schema_length=None) if rows else pl.DataFrame()

    def _quote_row(self, symbol: str, snapshot: Mapping[str, Any], session: Session) -> dict:
        trade = snapshot.get("latestTrade") or {}
        traded = _instant(trade.get("t"))
        row: dict[str, Any] = {
            "symbol": symbol,
            "last": trade.get("p") or None,
            "quote_time": traded,
            "session_date": traded.astimezone(EASTERN).date() if traded else None,
        }
        if self.name == LIVE:
            return row
        bar, before = snapshot.get("dailyBar"), snapshot.get("prevDailyBar")
        if _day(bar) == session.date:
            row.update(
                open=bar.get("o"),
                high=bar.get("h"),
                low=bar.get("l"),
                volume=bar.get("v"),
                avg_price=bar.get("vw"),
                amount=(bar.get("vw") or 0) * (bar.get("v") or 0) or None,
                session_close=bar.get("c"),
                vendor_prev_close=(before or {}).get("c"),
                session_date=session.date,
            )
        elif bar and _day(bar) is not None and _day(bar) < session.date:
            # No regular trading yet today (pre-market): the day bar is the last session's.
            row["vendor_prev_close"] = bar.get("c")
        return row

    def _parse_minutes(self, answer: Mapping[str, Any], session: Session) -> pl.DataFrame:
        rows = []
        for symbol, bars in (answer.get("bars") or {}).items():
            volume = amount = 0.0
            for bar in bars or ():
                begun = _instant(bar.get("t"))
                if begun is None:
                    continue
                size = bar.get("v") or 0
                volume += size
                amount += (bar.get("vw") or bar.get("c") or 0) * size
                rows.append(
                    {
                        "symbol": symbol,
                        "minute": begun + timedelta(minutes=1),
                        "price": bar.get("c"),
                        "avg_price": amount / volume if volume else None,
                        "volume": size,
                        "amount": (bar.get("vw") or 0) * size or None,
                        "session_date": session.date,
                    }
                )
        return pl.DataFrame(rows, infer_schema_length=None) if rows else pl.DataFrame()
