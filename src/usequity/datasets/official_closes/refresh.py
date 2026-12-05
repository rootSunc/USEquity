"""Official-close backfill and the closing prices used to derive adjustment factors."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date

import polars as pl
from equitylake_core.coverage import attempted
from equitylake_core.lake import Lake
from equitylake_core.source import Fetcher, FetchError

from usequity.datasets.daily_bars import coverage as bar_coverage
from usequity.datasets.official_closes.source import fetch_session, listing_on
from usequity.health import Report
from usequity.sources import alpaca


def closes(lake: Lake) -> pl.DataFrame:
    """Every stored session's close for pricing dividends: the official close where known.

    ``symbol``, ``date``, ``close``. Alpaca's own close is the last sale, which for
    a thinly traded name, or a fund before mid-2022, is not the official close.
    """
    bars = Lake.load(lake, "daily_bars", columns=["symbol", "date", "close"])
    official = Lake.load(lake, "official_closes", columns=["symbol", "date", "price"])
    return closing_prices(bars, official)


def closing_prices(bars: pl.DataFrame, official: pl.DataFrame) -> pl.DataFrame:
    if official.is_empty():
        return bars
    return (
        bars.join(official, on=["symbol", "date"], how="left")
        .with_columns(close=pl.coalesce("price", "close"))
        .drop("price")
    )


def fetch_official_closes(
    lake: Lake,
    fetcher: Fetcher,
    report: Report,
    start: date,
    end: date | None = None,
    *,
    progress: Callable[[str], None] = lambda _line: None,
) -> int:
    """Official closes of every session from *start* that has bars and none yet; one snapshot a month.

    Returns the sessions fetched. A month is written as soon as its sessions are
    in, so a long backfill can stop and be run again.
    """
    calendar = Lake.load(lake, "trading_calendar", start=start, end=end)
    bars = Lake.load(lake, "daily_bars", start=start, end=end, columns=["date", "symbol"])
    have = set(
        Lake.load(lake, "official_closes", start=start, end=end, columns=["date"])["date"]
        .unique()
        .to_list()
    )
    # A late bar can reopen a session previously answered with rows or no prints.
    with lake.catalog() as catalog:
        attempts = attempted(catalog, "official_closes")
    empty_days = attempts.filter(pl.col("outcome") == "empty")["period"]
    partial_days = attempts.filter(pl.col("outcome") == "partial")["period"]
    have |= {date.fromisoformat(period) for period in empty_days}
    partial = {date.fromisoformat(period) for period in partial_days}
    have -= partial
    owed = sorted(set(bars["date"].unique().to_list()) - have, reverse=True)
    if not owed:
        return 0
    history = Lake.load(lake, "symbol_history")
    known = Lake.load(lake, "securities")
    close_at = dict(calendar.select("date", "close_at").iter_rows())
    symbols_by_day = bar_coverage.symbols_by_day(bars)
    done = 0
    for month in sorted({day.replace(day=1) for day in owed}, reverse=True):
        frames: dict[date, pl.DataFrame] = {}
        empty: list[date] = []
        for day in [d for d in owed if d.replace(day=1) == month]:
            symbols = sorted(symbols_by_day[day])
            try:
                found = fetch_session(
                    fetcher,
                    day,
                    close_at[day],
                    symbols,
                    listing_on(history, known, day),
                )
            except FetchError as exc:
                report.notes.append(f"{day}: official closes not fetched ({exc})")
                if day not in report.missing:
                    report.missing.append(day)
                continue
            if found.is_empty():
                empty.append(day)
            else:
                frames[day] = found
            done += 1
        if frames or empty:
            with lake.write(f"official-closes-{month:%Y%m}") as write:
                if frames:
                    batch = pl.concat(list(frames.values())).with_columns(
                        source=pl.lit(alpaca.NAME)
                    )
                    if write.put("official_closes", batch) == batch.height:
                        write.complete(
                            "official_closes", [day.isoformat() for day in frames if day in partial]
                        )
                    else:
                        write.partial("official_closes", [day.isoformat() for day in frames])
                        report.missing.extend(day for day in frames if day not in report.missing)
                if empty:
                    # Asked and no closing print: answered, not to be asked again.
                    write.empty("official_closes", [day.isoformat() for day in empty])
                commit = write.commit(message=f"official_closes {month:%Y-%m}")
            if commit is not None:
                report.commits.append(commit)
            progress(
                f"official closes {month:%Y-%m}: {sum(f.height for f in frames.values()):,} rows, "
                f"{len(frames) + len(empty)} sessions"
            )
    return done
