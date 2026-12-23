"""Small, unarchived intraday requests under the same source policies as sync."""

from __future__ import annotations

import json
import math
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from urllib.parse import quote

import polars as pl
from equitylake_core.source import Fetcher, Request, gather

from usequity.calendar import EASTERN
from usequity.datasets.daily_bars import alpaca, massive
from usequity.datasets.official_closes import alpaca as tape
from usequity.sources.alpaca import SYMBOLS_PER_REQUEST, next_page
from usequity.symbols import plain


class Incomplete(Exception):
    """Only raise with a safe diagnostic, never a response or credentials."""


def require(ok, reason: str) -> None:
    if not ok:
        raise Incomplete(reason)


def number(value, *, positive=False):
    require(
        type(value) in (float, int)
        and math.isfinite(value)
        and value >= 0
        and (not positive or value > 0),
        "invalid market value",
    )
    return value


def _bar(row):
    for k in "ohlc":
        number(row[k], positive=True)
    number(row["v"], positive=True)
    require(isinstance(row["n"], int) and row["n"] > 0, "invalid trade count")
    return row


@dataclass
class _Pages:
    """Gather a whole window before pairing trades with bars across page boundaries."""

    request: Request
    tokens: set[str] = field(default_factory=set)

    def plan(self, gaps):
        return [replace(self.request, archive=False)]

    def following(self, request, body, earlier):
        if request.source != "alpaca":
            return None
        page = json.loads(body)
        require("next_page_token" in page and not page.get("message"), "invalid SIP page")
        token = page["next_page_token"]
        if token is not None:
            require(
                isinstance(token, str) and token and token not in self.tokens,
                "bad SIP continuation",
            )
            self.tokens.add(token)
        return next_page(request, body)

    def parse(self, request, body):
        return pl.DataFrame({"payload": [body]})


def _pages(client, request):
    batch = gather(client, _Pages(request), pl.DataFrame())
    if batch.failed:
        raise batch.failed[0]
    return batch.rows["payload"]


def _reference(client: Fetcher, request: Request) -> list:
    data = json.loads(_pages(client, request).item())
    rows = data.get("results", [])
    require(
        data.get("status") in {"OK", "DELAYED"}
        and data.get("adjusted") is False
        and not data.get("next_url")
        and data.get("resultsCount") == len(rows)
        and data.get("queryCount", 0) < 50000,
        "invalid or truncated Massive response",
    )
    if "/ticker/" in request.url:
        require(data.get("ticker") == request.key.split("/")[-1], "wrong Massive ticker")
    return rows


def _time(ms, day):
    when = datetime.fromtimestamp(ms / 1000, EASTERN)
    require(when.date() == day, "wrong Massive session")
    return when


def daily(client: Fetcher, day: date) -> dict:
    bars = {}
    for row in _reference(client, massive.grouped_request(day)):
        symbol = row["T"]
        if plain(symbol) and number(row["v"]):
            _time(row["t"], day)
            require(symbol not in bars, "duplicate reference bar")
            bars[symbol] = _bar(row)
    require(bars, "missing reference day")
    return bars


def minutes(client: Fetcher, day: date, symbol: str) -> dict:
    url = f"https://api.massive.com/v2/aggs/ticker/{quote(symbol, safe='')}/range/1/minute/{day}/{day}"
    request = Request(
        "massive",
        f"minute/{day}/{symbol}",
        url,
        (("adjusted", "false"), ("sort", "asc"), ("limit", "50000")),
        archive=False,
    )
    bars = {}
    rows = _reference(client, request)
    for row in rows:
        when = datetime.fromtimestamp(row["t"] / 1000, EASTERN)
        # A Monday response can start with the previous evening's overnight tape.
        if when.date() == day - timedelta(days=1) and when.hour >= 20:
            continue
        require(when.date() == day, "wrong Massive session")
        key = when.strftime("%H:%M")
        require(not row["t"] % 60000 and key not in bars, "bad reference minute")
        bars[key] = _bar(row)
    require(not rows or bars, "missing requested session")
    return bars


def _read(client: Fetcher, req: Request, key: str, symbols: set, start, stop) -> dict:
    result = defaultdict(list)
    seen = set()
    for body in _pages(client, req):
        page = json.loads(body)
        require(key in page, "invalid SIP page")
        group = page[key]
        require(group is None or isinstance(group, dict), "invalid SIP data")
        for symbol, items in (group or {}).items():
            require(symbol in symbols, "unexpected SIP ticker")
            for row in items:
                stamp = datetime.fromisoformat(row["t"])
                require(start <= stamp < stop, "SIP row outside requested window")
                minute = stamp.astimezone(EASTERN).strftime("%H:%M")
                slot = symbol, minute
                if key == "bars":
                    require(
                        not (stamp.second or stamp.microsecond or result[slot]),
                        "duplicate or invalid SIP minute",
                    )
                    _bar(row)
                else:
                    # Separate FINRA reporting facilities can reuse the same trade ID.
                    ident = symbol, row["x"], row.get("f"), row["i"]
                    require(ident not in seen, "duplicate SIP trade")
                    seen.add(ident)
                    number(row["s"], positive=True)
                    number(row["p"], positive=True)
                    require(
                        isinstance(row["c"], list) and row["z"] in ("A", "B", "C"),
                        "invalid SIP conditions",
                    )
                result[slot].append(row)
    return result


def window(
    client: Fetcher, symbols: list[str], start: datetime, stop: datetime
) -> Iterator[tuple[str, str, dict | None, list]]:
    """One symbol-minute at a time. Preserve rows where only one side was served."""
    day = start.astimezone(EASTERN).date()
    # Inclusive API bounds. The last trade can be stamped to the nanosecond.
    last = (stop.astimezone(UTC) - timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%S.999999999Z")
    first = start.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    for pos in range(0, len(symbols), SYMBOLS_PER_REQUEST):
        batch = symbols[pos : pos + SYMBOLS_PER_REQUEST]
        bars = next(alpaca.bars_requests(batch, day, day)).with_params(
            timeframe="1Min", start=first, end=last
        )
        ticks = next(tape.trades_requests(batch, start, stop)).with_params(end=last)
        minutes = _read(client, bars, "bars", set(batch), start, stop)
        trades = _read(client, ticks, "trades", set(batch), start, stop)
        for key in sorted(minutes.keys() | trades.keys()):
            yield *key, minutes[key][0] if key in minutes else None, trades.get(key, [])
