"""Keep evidence of an incomplete session alongside its bars."""

from datetime import date

import polars as pl
from equitylake_core.coverage import attempted, partial
from equitylake_core.lake import Lake, LakeWrite


def pending(lake: Lake) -> dict[date, set[str]]:
    """Sessions still owed and the specific symbols known to be missing."""
    with lake.catalog() as catalog:
        cells = partial(attempted(catalog, "daily_bars"))
    found: dict[date, set[str]] = {}
    for period, entity in cells.iter_rows():
        symbols = found.setdefault(date.fromisoformat(period), set())
        if entity:
            symbols.add(entity)
    return found


def record(
    write: LakeWrite, day: date, previous: set[str] | None, missing: set[str] | None
) -> None:
    """Record only a change to the gap; an empty set means discovery still needs retrying."""
    if previous == missing:
        return
    period = day.isoformat()
    resolved = (previous or set()) - (missing or set())
    write.complete("daily_bars", [(period, symbol) for symbol in sorted(resolved)])
    if missing is None:
        write.complete("daily_bars", [period])
    else:
        cells = [(period, symbol) for symbol in sorted(missing - (previous or set()))]
        if previous is None:
            cells.append((period, ""))
        write.partial("daily_bars", cells)


def symbols_by_day(bars: pl.DataFrame) -> dict[date, set[str]]:
    return {
        day: set(part["symbol"])
        for (day,), part in bars.partition_by("trade_date", as_dict=True).items()
    }
