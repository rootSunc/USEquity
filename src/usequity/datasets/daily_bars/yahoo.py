"""Yahoo Finance's chart endpoint: daily bars, splits and dividends of one ticker.

What it serves is not what the lake stores, so the parser undoes it:

* **Today's ticker.** History is stitched onto the ticker a security has
  now (``META`` returns Facebook's 2016 bars), and a delisted ticker returns
  nothing. Rows are stored under the ticker asked for.
* **Old tickers answered with the new.** Asked for a ticker a security left
  (BBBY after it became NXH), Yahoo returns the successor's whole series
  under the old name; a watchlist should list today's tickers.
* **Adjusted prices.** Open, high, low and close, and dividend amounts, are
  divided by every later split. Multiplying back by Yahoo's own split ratios
  restores raw prices. Yahoo lists a spin-off as a split with an odd ratio
  (GE: 1000:1281) and adjusts for it too, but some weeks late (MOD's
  1086:1000 of 2026-10-02 was listed and not yet applied six weeks later).
  Rows before an odd event younger than ``SETTLED`` are flagged, and the
  ticker is fetched again whole until none is.

Measured on 499 of the most traded listed tickers, 2016 to 2026-11, against
the lake's Alpaca bars: highs and lows agree on 98.9% of rows, closes 98.3%
(most misses are tickers that meant another security before), volume within
1% on 45%; dividends within 1% on 93% after the split adjustment is undone.
500 requests at two a second were all answered.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import polars as pl
from equitylake_core.source import Request

from usequity.datasets.daily_bars.spec import GUESSED
from usequity.sources.yahoo import NAME

CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
#: How old an odd-ratio event must be before Yahoo's prices are trusted to include it.
SETTLED = timedelta(days=120)

BARS_SCHEMA = {
    "trade_date": pl.Date,
    "symbol": pl.String,
    "open": pl.Float64,
    "high": pl.Float64,
    "low": pl.Float64,
    "close": pl.Float64,
    "volume": pl.Float64,
    "vwap": pl.Float64,
    "trades": pl.Int64,
    "flags": pl.List(pl.String),
}


def vendor_symbol(symbol: str) -> str:
    """Yahoo spells a share class with a dash: BRK.B is BRK-B."""
    return symbol.replace(".", "-")


def _window(request: Request) -> tuple[str, date, date]:
    """The ticker and the inclusive dates a chart request asked for.

    The ticker is the cell's entity, so a share class (``BRK.B``) is not read
    out of the key by splitting on slashes. The dates are the key's last two
    parts.
    """
    start_text, end_text = request.key.split("/")[-2:]
    symbol = request.cells[0][1] if request.cells else request.key.split("/")[1]
    return symbol, date.fromisoformat(start_text), date.fromisoformat(end_text)


class YahooChart:
    """One chart request per ticker: its bars, and its corporate actions too.

    ``asks`` maps a ticker to the first day wanted. ``gather`` returns one
    frame per source, and this answer is the source of two datasets, so
    ``parse`` puts both kinds of row in that frame when ``actions`` is set.
    A row with ``trade_date`` is a bar; a row with ``ex_date`` is a corporate
    action. The step splits them (:func:`split_chart`) and writes each
    dataset. One request, whether or not the answer was archived.
    """

    def __init__(self, asks: dict[str, date], end: date, *, actions: bool = False):
        self.asks, self.end, self.actions = dict(asks), end, actions

    def plan(self, gaps: pl.DataFrame) -> list[Request]:
        if gaps.height and "entity" in gaps.columns:
            symbols = [entity for entity in gaps["entity"].to_list() if entity in self.asks]
        else:
            symbols = list(self.asks)
        planned = []
        for symbol in symbols:
            begin = self.asks[symbol]
            if begin > self.end:
                continue
            planned.append(
                replace(
                    chart_request(symbol, begin, self.end),
                    cells=((self.end.isoformat(), symbol),),
                )
            )
        return planned

    def parse(self, request: Request, body: bytes) -> pl.DataFrame:
        symbol, start, end = _window(request)
        bars, actions = parse_chart(body, symbol)
        if bars.height:
            bars = bars.filter(pl.col("trade_date").is_between(start, end))
        if not self.actions:
            return bars
        if actions.height:
            actions = actions.filter(pl.col("ex_date") >= start)
        if actions.is_empty():
            return bars
        if bars.is_empty():
            return actions
        return pl.concat([bars, actions], how="diagonal_relaxed")


def split_chart(frame: pl.DataFrame) -> tuple[pl.DataFrame, pl.DataFrame]:
    """The bars and the corporate actions in a :class:`YahooChart` answer."""
    empty_bars = pl.DataFrame(schema=BARS_SCHEMA)
    if frame.is_empty() or "trade_date" not in frame.columns:
        bars = empty_bars
    else:
        bars = frame.filter(pl.col("trade_date").is_not_null()).select(list(BARS_SCHEMA))
    if frame.is_empty() or "ex_date" not in frame.columns:
        actions = pl.DataFrame()
    else:
        keep = [
            column for column in frame.columns if column == "symbol" or column not in BARS_SCHEMA
        ]
        actions = frame.filter(pl.col("ex_date").is_not_null()).select(keep)
    return bars, actions


def chart_request(symbol: str, start: date, end: date) -> Request:
    """Daily bars and events of *symbol* from *start* to *end*, both included."""
    first = int(datetime.combine(start, datetime.min.time(), UTC).timestamp())
    last = int(datetime.combine(end + timedelta(days=1), datetime.min.time(), UTC).timestamp())
    return Request(
        NAME,
        f"chart/{symbol}/{start}/{end}",
        CHART_URL.format(symbol=vendor_symbol(symbol)),
        (
            ("period1", str(first)),
            ("period2", str(last)),
            ("interval", "1d"),
            ("events", "div,splits"),
        ),
    )


def _whole(ratio: float) -> bool:
    """A real split: n for 1, or 1 for n."""
    return any(abs(x - round(x)) < 1e-9 for x in (ratio, 1 / ratio))


def parse_chart(body: bytes, symbol: str) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Raw daily bars and the corporate actions of one chart answer, under *symbol*.

    Actions come in the ``corporate_actions`` columns (without ``seq``):
    splits with their ratio (an odd one restates a spin-off, as Massive's
    do), and USD cash dividends per share as paid, not as split-adjusted.
    """
    results = (json.loads(body).get("chart") or {}).get("result") or []
    if not results or not results[0].get("timestamp"):
        return pl.DataFrame(schema=BARS_SCHEMA), pl.DataFrame()
    result = results[0]
    offset = timedelta(seconds=result["meta"].get("gmtoffset") or 0)

    def day(stamp: int) -> date:
        return (datetime.fromtimestamp(stamp, UTC) + offset).date()

    quote = result["indicators"]["quote"][0]
    days = [day(stamp) for stamp in result["timestamp"]]
    events = result.get("events") or {}
    splits = sorted(
        (day(e["date"]), float(e["numerator"]), float(e["denominator"]))
        for e in (events.get("splits") or {}).values()
        if e.get("numerator") and e.get("denominator")
    )

    # Yahoo applies a spin-off's odd ratio to earlier prices, but some weeks late
    # (37 of 41 measured were applied; the one that was not was six weeks old).
    # Rows before a recent one are flagged, and the ticker is fetched again whole
    # until it is old enough to trust.
    last = days[-1]
    used = [(when, n / d, not _whole(n / d) and (last - when) < SETTLED) for when, n, d in splits]

    def factor(on: date) -> tuple[float, bool]:
        value, guessed = 1.0, False
        for when, ratio, odd in used:
            if when > on:
                value *= ratio
                guessed |= odd
        return value, guessed

    rows = []
    for i, on in enumerate(days):
        if quote["close"][i] is None:
            continue
        scale, guessed = factor(on)
        rows.append(
            {
                "trade_date": on,
                "symbol": symbol,
                **{
                    field: round(quote[field][i] * scale, 4)
                    for field in ("open", "high", "low", "close")
                },
                "volume": float(round((quote["volume"][i] or 0) / scale)),
                "vwap": None,
                "trades": None,
                "flags": [GUESSED] if guessed else [],
            }
        )
    bars = pl.DataFrame(rows, schema=BARS_SCHEMA)
    actions = [
        {
            "ex_date": when,
            "symbol": symbol,
            "action_type": "split" if n > d else "reverse_split",
            "split_from": d,
            "split_to": n,
            "kind": ("split" if n > d else "reverse_split") if _whole(n / d) else "odd_ratio",
        }
        for when, n, d in splits
        if n != d
    ]
    for dividend in (events.get("dividends") or {}).values():
        on = day(dividend["date"])
        scale, _ = factor(on)
        actions.append(
            {
                "ex_date": on,
                "symbol": symbol,
                "action_type": "cash_dividend",
                "cash": round(float(dividend["amount"]) * scale, 6),
                "currency": "USD",
                "kind": "regular",
            }
        )
    return bars, pl.DataFrame(actions)
