"""Daily bars on the first call: the lake when it exists, otherwise Yahoo.

``usequity.bars("AAPL", start="2024-01-01")`` is the on-ramp. A lake built
with ``useq init`` is preferred, because it keeps delisted names, ticker
changes and the official close. With no lake, Yahoo's chart endpoint answers
for today's ticker: unofficial, no delisted history, cached under
``~/.cache/usequity/bars``. Nothing is written to a lake.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import polars as pl

from usequity.query.adjust import normalize_adjust

MAX_SYMBOLS = 50
DEFAULT_DAYS = 60
CACHE_ENV = "USEQUITY_BARS_CACHE"
CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"


class BarsUnavailable(RuntimeError):
    """This bars request cannot be answered."""


def cache_root() -> Path:
    override = os.environ.get(CACHE_ENV)
    return Path(override).expanduser() if override else Path.home() / ".cache" / "usequity" / "bars"


def _day(value) -> date | None:
    if value is None or isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def window(start, end) -> tuple[date, date]:
    end_d = _day(end) or date.today()
    start_d = _day(start) or (end_d - timedelta(days=DEFAULT_DAYS))
    if start_d > end_d:
        raise BarsUnavailable(f"start {start_d} is after end {end_d}")
    return start_d, end_d


def lake_ready(root: str | Path | None = None) -> bool:
    from usequity import lake_root

    path = lake_root(root)
    return (path / "lake.json").is_file() or (path / "catalog.sqlite").is_file()


def _symbols(symbols: str | list[str]) -> list[str]:
    values = [symbols] if isinstance(symbols, str) else list(symbols)
    out = list(dict.fromkeys(symbol.strip().upper() for symbol in values if str(symbol).strip()))
    if not out:
        raise BarsUnavailable("bars() needs at least one symbol")
    if len(out) > MAX_SYMBOLS:
        raise BarsUnavailable(
            f"bars() fetches at most {MAX_SYMBOLS} symbols, got {len(out)}. "
            "Build a lake for a cross-section."
        )
    return out


def vendor_symbol(symbol: str) -> str:
    return symbol.replace(".", "-")


def parse_chart(body: bytes, symbol: str) -> tuple[pl.DataFrame, list[tuple[date, float]]]:
    """Raw daily bars and split ratios (new/old) from one Yahoo chart answer."""
    results = (json.loads(body).get("chart") or {}).get("result") or []
    if not results or not results[0].get("timestamp"):
        return pl.DataFrame(), []
    result = results[0]
    offset = timedelta(seconds=result["meta"].get("gmtoffset") or 0)

    def day(stamp: int) -> date:
        return (datetime.fromtimestamp(stamp, UTC) + offset).date()

    quote = result["indicators"]["quote"][0]
    days = [day(stamp) for stamp in result["timestamp"]]
    events = result.get("events") or {}
    splits = sorted(
        (day(event["date"]), float(event["numerator"]) / float(event["denominator"]))
        for event in (events.get("splits") or {}).values()
        if event.get("numerator") and event.get("denominator")
    )

    def factor(on: date) -> float:
        value = 1.0
        for when, ratio in splits:
            if when > on:
                value *= ratio
        return value

    rows = []
    for i, on in enumerate(days):
        if quote["close"][i] is None:
            continue
        scale = factor(on)
        volume = quote["volume"][i]
        rows.append(
            {
                "trade_date": on,
                "symbol": symbol,
                "open": round(quote["open"][i] * scale, 4)
                if quote["open"][i] is not None
                else None,
                "high": round(quote["high"][i] * scale, 4)
                if quote["high"][i] is not None
                else None,
                "low": round(quote["low"][i] * scale, 4) if quote["low"][i] is not None else None,
                "close": round(quote["close"][i] * scale, 4),
                "volume": None if volume is None else float(round(volume / scale)),
                "source": "yahoo",
                "origin": "live",
            }
        )
    return pl.DataFrame(rows), splits


def _cache_path(symbol: str, start: date, end: date) -> Path:
    safe = symbol.replace(".", "_")
    return cache_root() / f"{safe}_{start.isoformat()}_{end.isoformat()}.parquet"


def _read_cache(symbol: str, start: date, end: date) -> pl.DataFrame | None:
    path = _cache_path(symbol, start, end)
    if not path.is_file() or date.fromtimestamp(path.stat().st_mtime) != date.today():
        return None
    return pl.read_parquet(path)


def fetch_chart(symbol: str, start: date, end: date) -> bytes:
    first = int(datetime.combine(start, datetime.min.time(), UTC).timestamp())
    last = int(datetime.combine(end + timedelta(days=1), datetime.min.time(), UTC).timestamp())
    query = urlencode(
        {
            "period1": str(first),
            "period2": str(last),
            "interval": "1d",
            "events": "div,splits",
        }
    )
    request = Request(
        f"{CHART_URL.format(symbol=vendor_symbol(symbol))}?{query}",
        headers={"User-Agent": "Mozilla/5.0"},
    )
    with urlopen(request, timeout=20) as response:  # noqa: S310 — Yahoo chart is HTTPS
        return response.read()


def _adjust(frame: pl.DataFrame, splits: list[tuple[date, float]], how: str) -> pl.DataFrame:
    if frame.is_empty() or how is None:
        return frame
    how = normalize_adjust(how)
    if how not in ("hfq", "qfq"):
        raise BarsUnavailable(
            "without a lake, adjust= is 'split'/'qfq' or 'backward'/'hfq' (splits only). "
            "total_return needs the lake's dividends."
        )
    # hfq keeps the first bar's scale: a 2-for-1 split doubles later factors.
    days = frame["trade_date"].to_list()
    factor = []
    current = 1.0
    split_on = {when: ratio for when, ratio in splits}
    for on in days:
        if on in split_on:
            current *= split_on[on]
        factor.append(current)
    factors = pl.Series("factor", factor)
    out = frame.with_columns(factors)
    if how == "qfq":
        last = factor[-1] if factor else 1.0
        out = out.with_columns((pl.col("factor") / last).alias("factor"))
    return out.with_columns(
        (pl.col("open") * pl.col("factor")).alias("adj_open"),
        (pl.col("high") * pl.col("factor")).alias("adj_high"),
        (pl.col("low") * pl.col("factor")).alias("adj_low"),
        (pl.col("close") * pl.col("factor")).alias("adj_close"),
        pl.lit(True).alias("adj_is_exact"),
    ).drop("factor")


def bars(
    symbols: str | list[str],
    *,
    start=None,
    end=None,
    adjust: str | None = None,
    root: str | Path | None = None,
    lake: bool | None = None,
    fetch=fetch_chart,
) -> pl.DataFrame:
    """Daily bars of *symbols*.

    With a lake, same as ``open_lake().load("daily_bars", ...)``. With none,
    Yahoo answers for today's ticker. ``lake=False`` skips the lake even if
    one exists.
    """
    names = _symbols(symbols)
    use_lake = lake_ready(root) if lake is None else lake
    if use_lake:
        from usequity import open_lake

        return open_lake(root).load(
            "daily_bars", symbols=names, start=start, end=end, adjust=adjust
        )

    start_d, end_d = window(start, end)
    # Yahoo adjusts every bar by splits after it, including splits after *end*.
    # Asking through today keeps those later events in the answer.
    fetch_end = max(end_d, date.today())
    parts = []
    missing = []
    for symbol in names:
        cached = _read_cache(symbol, start_d, end_d)
        if cached is not None and adjust is None:
            parts.append(cached)
            continue
        body = fetch(symbol, start_d, fetch_end)
        frame, splits = parse_chart(body, symbol)
        if frame.height:
            frame = frame.filter(pl.col("trade_date").is_between(start_d, end_d))
        if frame.height:
            path = _cache_path(symbol, start_d, end_d)
            path.parent.mkdir(parents=True, exist_ok=True)
            frame.write_parquet(path)
            parts.append(_adjust(frame, splits, adjust) if adjust else frame)
        else:
            missing.append(symbol)
    if missing:
        raise BarsUnavailable(
            f"no daily bars for {missing} in {start_d}..{end_d}. "
            "Yahoo has no history for a delisted ticker; build a lake for that."
        )
    return pl.concat(parts, how="diagonal_relaxed").sort("symbol", "trade_date")


load_bars = bars
