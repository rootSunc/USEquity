"""Replaying the kept answers of the last sessions against the rows published from them.

A parser or a write that drops, changes or invents rows shows up here, not
in the rules of one table: the raw archive holds what Alpaca said, so the
rows published from it can be compared with what the same parser makes of
it now. The rule is CNEquity's, from its replay check:

* every published row is in some kept answer (a row no answer holds, or
  one that differs from every answer, is a ``fail``);
* every row of a kept answer the lake would accept is published (one that
  is not is a ``warn``: it may have been taken out on purpose).

``daily_bars`` is replayed from Alpaca's bar pages, ``official_closes`` from
the closing trades a daily sync keeps (a backfill does not keep them, so a
session without them is skipped and said so). Only rows whose ``source`` is
Alpaca are compared. Read-only: nothing is fetched or written.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date

import polars as pl
from equitylake_core.lake import Lake
from equitylake_core.raw import RawArchive

from usequity.datasets.daily_bars.alpaca import parse_bars
from usequity.datasets.official_closes import listing_on, select
from usequity.datasets.official_closes.alpaca import PRINTS_SCHEMA, parse_closing_prints
from usequity.sources import alpaca
from usequity.symbols import plain

__all__ = ["SESSIONS", "replay"]

#: How many of the last stored sessions are replayed.
SESSIONS = 5

#: What a bar page says, as ``daily_bars`` stores it.
_BAR_COLUMNS = ("trade_date", "symbol", "open", "high", "low", "last", "volume", "vwap", "trades")
_CLOSE_COLUMNS = ("trade_date", "symbol", "price", "basis", "venue")
#: Published rows a result names.
SAMPLE = 5


def replay(lake: Lake, *, sessions: int = SESSIONS) -> list[tuple[str, str, str]]:
    """``(name, state, detail)`` for each replayed dataset, over its last *sessions*."""
    days = _last_sessions(lake, sessions)
    if not days:
        return [("replay", "info", "no Alpaca bars to replay")]
    entries = [
        entry
        for entry in RawArchive(lake.root).entries(alpaca.NAME)
        if entry["status"] == 200 and entry["key"].startswith(("bars/", "trades/"))
    ]
    archive = RawArchive(lake.root)
    return [_bars(lake, archive, entries, days), _closes(lake, archive, entries, days)]


def _last_sessions(lake: Lake, count: int) -> list[date]:
    with lake.catalog() as catalog:
        if not catalog.has_table("daily_bars"):
            return []
    stored = Lake.load(
        lake, "daily_bars", columns=["trade_date"], where=pl.col("source") == alpaca.NAME
    )
    return sorted(stored["trade_date"].unique().to_list())[-count:]


def _window(entry: dict) -> tuple[str, str]:
    """The first and last day a kept request asked for (``kind/start/end/number``)."""
    _kind, start, end, _rest = entry["key"].split("/", 3)
    return start[:10], end[:10]


def _kept(archive: RawArchive, entries: Iterable[dict], kind: str, days: list[date]):
    """Each kept *kind* answer that asked for one of *days*, with those days."""
    wanted = {day.isoformat(): day for day in days}
    for entry in entries:
        if not entry["key"].startswith(f"{kind}/"):
            continue
        start, end = _window(entry)
        asked = [day for text, day in wanted.items() if start <= text <= end]
        if asked:
            yield archive.body(alpaca.NAME, entry), asked


def _bars(lake: Lake, archive: RawArchive, entries, days: list[date]) -> tuple[str, str, str]:
    name = "replay daily_bars"
    frames = [
        parse_bars(body).filter(pl.col("trade_date").is_in(asked))
        for body, asked in _kept(archive, entries, "bars", days)
    ]
    if not frames:
        return (name, "info", f"no kept bar pages for the last {len(days)} sessions")
    said = (
        pl.concat(frames)
        .rename({"close": "last"})
        .filter(pl.col("symbol").map_elements(plain, return_dtype=pl.Boolean))
        .with_columns(pl.col("volume").cast(pl.Float64))
        .select(_BAR_COLUMNS)
        .unique()
    )
    stored = (
        Lake.load(
            lake,
            "daily_bars",
            columns=list(_BAR_COLUMNS),
            where=pl.col("trade_date").is_in(days) & (pl.col("source") == alpaca.NAME),
        )
        .with_columns(pl.col("volume").cast(pl.Float64))
        .select(_BAR_COLUMNS)
    )
    return _compare(name, stored, said, ("trade_date", "symbol"), days)


def _closes(lake: Lake, archive: RawArchive, entries, days: list[date]) -> tuple[str, str, str]:
    name = "replay official_closes"
    prints: dict[date, list[pl.DataFrame]] = {}
    for body, asked in _kept(archive, entries, "trades", days):
        for day in asked:
            prints.setdefault(day, []).append(parse_closing_prints(body))
    if not prints:
        return (name, "info", f"no kept closing trades for the last {len(days)} sessions")
    history = Lake.load(lake, "security_attributes")
    known = Lake.load(lake, "securities")
    replayed = []
    for day, frames in sorted(prints.items()):
        found = pl.concat(frames).unique() if frames else pl.DataFrame(schema=PRINTS_SCHEMA)
        replayed.append(select(found, listing_on(history, known, day), day))
    said = pl.concat(replayed).with_columns(pl.col("trade_date").cast(pl.Date))
    stored = Lake.load(
        lake,
        "official_closes",
        columns=list(_CLOSE_COLUMNS),
        where=pl.col("trade_date").is_in(sorted(prints)) & (pl.col("source") == alpaca.NAME),
    )
    skipped = len(days) - len(prints)
    found = _compare(
        name,
        stored.select(_CLOSE_COLUMNS),
        said.select(_CLOSE_COLUMNS),
        ("trade_date", "symbol"),
        sorted(prints),
    )
    if skipped:
        return (found[0], found[1], f"{found[2]}; {skipped} session(s) without kept trades")
    return found


def _compare(
    name: str, stored: pl.DataFrame, said: pl.DataFrame, key: tuple[str, ...], days: list[date]
) -> tuple[str, str, str]:
    columns = list(stored.columns)
    unheld = stored.join(said, on=columns, how="anti", nulls_equal=True)
    unsaid = unheld.join(said.select(key).unique(), on=list(key), how="anti")
    differs = unheld.height - unsaid.height
    unpublished = said.join(stored.select(key), on=list(key), how="anti").select(key).unique()
    span = f"{days[0]} to {days[-1]}" if len(days) > 1 else f"{days[0]}"
    problems, state = [], "ok"
    if differs:
        problems.append(f"{differs:,} rows differ from every kept answer ({_sample(unheld, key)})")
        state = "fail"
    if unsaid.height:
        problems.append(f"{unsaid.height:,} rows in no kept answer ({_sample(unsaid, key)})")
        state = "fail"
    if unpublished.height:
        problems.append(f"{unpublished.height:,} answered rows not published")
        state = state if state == "fail" else "warn"
    detail = "; ".join(problems) or f"{stored.height:,} rows match their kept answers"
    return (name, state, f"{span}: {detail}")


def _sample(frame: pl.DataFrame, key: tuple[str, ...]) -> str:
    rows = frame.select(key).sort(list(key)).head(SAMPLE).iter_rows()
    return ", ".join(" ".join(str(value) for value in row) for row in rows)
