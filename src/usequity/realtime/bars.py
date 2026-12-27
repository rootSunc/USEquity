"""``usequity.bars``: the lake's daily bars, with the current session's bar from the quote.

The lake holds a session's bar once the daily sync has run; until then, and
during the session, ``include_now=True`` adds one more row per security, made
from its consolidated-tape quote (``alpaca_delayed``: 15 minutes behind while
the session runs): the day's open, high, low, the regular session's latest
price as the close (``session_close``, so an after-hours trade never becomes
the close), volume and VWAP so far. It is marked ``origin="realtime"`` (lake
rows ``"lake"``) and is not written anywhere. A session with no regular
trading yet (pre-market) adds nothing.

**Adjusted prices.** The lake has no factor for a session it does not hold
yet, so the row takes the factor of the security's last lake bar times the
step the session's ex-dates make, from ``corporate_actions`` (which lists
them in advance) and the session's previous close:

* no split, stock dividend, spin-off or USD cash dividend goes ex: the factor
  carries over, and ``adj_is_exact`` is the bar before's;
* a split or stock dividend every source states the same ratio for: prices
  step by its inverse and volumes by the ratio itself, as in the lake;
* ``total_return`` and a USD cash dividend: prices also step by
  ``prev_close / (prev_close - cash)``, the previous close in the session's
  terms, as the lake's factors do;
* a disputed ratio, a spin-off, a dividend without a previous close, or a lake
  that misses the session before: the factor carries over.

Each row of the last two kinds is ``adj_is_exact=False`` until the lake has the
session: the lake may date a split a session later when the prices do not show
it (``adj_factors``). ``qfq`` anchors on the last bar, now the live one, so the
earlier rows are divided by the same step.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

import polars as pl

from usequity.query.adjust import normalize_adjust
from usequity.realtime.alpaca import DELAYED
from usequity.realtime.market import previous_session

#: The price columns ``load()`` adjusts in ``daily_bars``.
PRICES = ("open", "high", "low", "close", "last", "vwap")


def bars(
    client,
    symbols: str | Sequence[str],
    *,
    start=None,
    end=None,
    adjust: str | None = None,
    include_now: bool = False,
) -> pl.DataFrame:
    """Daily bars of *symbols* from the lake, plus the live session's when *include_now*."""
    if client.root is None:
        raise ValueError("bars() reads the lake's daily bars; no lake was found (`useq init`)")
    from usequity import open_lake

    adjust = normalize_adjust(adjust)
    queries = [symbols] if isinstance(symbols, str) else list(symbols)
    resolved = list(dict.fromkeys(client._market.resolve(queries)))
    history = open_lake(client.root).load(
        "daily_bars", start=start, end=end, adjust=adjust, symbols=resolved
    )
    history = history.with_columns(origin=pl.lit("lake"))
    if include_now:
        history = with_now(client, history, resolved, adjust=adjust, start=start, end=end)
    return history.sort("symbol", "trade_date", maintain_order=True)


def _day(value) -> date | None:
    if value is None or isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def with_now(
    client,
    history: pl.DataFrame,
    symbols: list[str],
    *,
    adjust: str | None,
    start=None,
    end=None,
) -> pl.DataFrame:
    """*history* (marked ``origin``) and each security's live session bar after it."""
    adjust = normalize_adjust(adjust)
    first, last_day = _day(start), _day(end)
    quotes = client.quote(symbols, source=DELAYED)
    owner = pl.coalesce("security_id", pl.lit("ticker:") + pl.col("symbol"))
    latest = {
        row["_owner"]: row
        for row in history.with_columns(_owner=owner)
        .sort("trade_date")
        .group_by("_owner")
        .last()
        .iter_rows(named=True)
    }
    rows, steps = [], {}
    for quote in quotes.with_columns(_owner=owner).iter_rows(named=True):
        day = quote["session_date"]
        if quote["session_close"] is None or quote["open"] is None or day is None:
            continue  # no regular trading in the session yet
        if (first is not None and day < first) or (last_day is not None and day > last_day):
            continue
        before = latest.get(quote["_owner"])
        if before is not None and day <= before["trade_date"]:
            continue  # the lake already has this session
        actions = client._market.actions(day)
        row, step = _now_row(quote, before, adjust, actions)
        rows.append(row)
        steps[quote["_owner"]] = step
    if not rows:
        return history
    now = pl.DataFrame(rows, infer_schema_length=None)
    if adjust == "qfq" and history.height:
        history = _reanchored(history, steps)
    return pl.concat([history, now], how="diagonal_relaxed")


def _now_row(
    quote: dict, before: dict | None, adjust: str | None, actions: pl.DataFrame
) -> tuple[dict, tuple[float, float]]:
    """The live session's bar, and the (price, volume) step its factors make."""
    close = quote["session_close"]
    row = {
        "trade_date": quote["session_date"],
        "symbol": quote["symbol"],
        "open": quote["open"],
        "high": quote["high"],
        "low": quote["low"],
        "close": close,
        "volume": quote["volume"],
        "vwap": quote["avg_price"],
        "trades": None,
        "source": quote["source"],
        "flags": [],
        "last": close,
        "close_basis": None,
        "security_id": quote["security_id"],
        "origin": "realtime",
    }
    if adjust is None:
        return row, (1.0, 1.0)
    price_step, volume_step, exact = _step(quote, before, adjust, actions)
    price_factor = volume_factor = 1.0
    if before is not None and before.get("adj_close") is not None and before["close"]:
        price_factor = before["adj_close"] / before["close"]
        exact = exact and bool(before.get("adj_is_exact"))
        if before.get("adj_volume") is not None and before.get("volume"):
            volume_factor = before["adj_volume"] / before["volume"]
    else:
        exact = False
    if adjust == "qfq":  # anchored on this bar
        price_factor = volume_factor = 1.0
    else:
        price_factor, volume_factor = price_factor * price_step, volume_factor * volume_step
    for column in PRICES:
        value = row[column]
        row[f"adj_{column}"] = value * price_factor if value is not None else None
    volume = row["volume"]
    row["adj_volume"] = volume * volume_factor if volume is not None else None
    row["adj_is_exact"] = exact
    return row, (price_step, volume_step)


def _step(
    quote: dict, before: dict | None, adjust: str, actions: pl.DataFrame
) -> tuple[float, float, bool]:
    """How the price and volume factors move into the live session, and whether exactly."""
    if before is None or previous_session(quote["session_date"]) != before["trade_date"]:
        return 1.0, 1.0, False  # the lake misses the session before
    found = (
        actions.filter(pl.col("security_id") == quote["security_id"])
        if quote["security_id"] is not None
        else actions.clear()
    )
    event = found.row(0, named=True) if found.height else {}
    ratio = event.get("_ratio") or 1.0
    cash = (event.get("_cash") or 0.0) if adjust == "total_return" else 0.0
    if event.get("_known", True) and ratio == 1.0 and not cash:
        return 1.0, 1.0, True  # nothing this adjustment counts goes ex
    if not event["_known"]:
        return 1.0, 1.0, False
    price_step, volume_step = 1.0 / ratio, ratio
    if cash:
        prev = quote["prev_close"]
        if not prev or cash >= prev:
            return price_step, volume_step, False
        price_step *= prev / (prev - cash)
    return price_step, volume_step, False


def _reanchored(history: pl.DataFrame, steps: dict[str, tuple[float, float]]) -> pl.DataFrame:
    """qfq rows anchored on the live bar instead of the lake's last one."""
    owner = pl.coalesce("security_id", pl.lit("ticker:") + pl.col("symbol"))

    def scale(at: int) -> pl.Expr:
        return owner.replace_strict(
            {key: 1 / step[at] for key, step in steps.items()},
            default=1.0,
            return_dtype=pl.Float64,
        )

    prices = [f"adj_{column}" for column in PRICES if f"adj_{column}" in history.columns]
    out = history.with_columns([pl.col(column) * scale(0) for column in prices])
    if "adj_volume" in out.columns:
        out = out.with_columns(pl.col("adj_volume") * scale(1))
    return out
