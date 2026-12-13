"""One security, one regular ticker a day.

The build joins tickers by name changes and FIGIs. Some joins leave a
security holding two regular tickers on the same days. Measured on the clone
2026-12-09: 40 pairs in 33 securities, for three reasons.

* A handover the sources date a few days apart: the old ticker's record ends
  on or after the new ticker's first day (SYMC to NLOK, RBS to NWG).
* A ticker whose start nothing dates, so it reaches back over the security's
  earlier ticker (NYCB over NYB), or a stale record of the old ticker that is
  still open beside the new one (OCUP beside IRD from the rename day on).
* Two lines that really did trade side by side for months under one share-class
  FIGI or one rename (a SPAC's shares and its rights, COLA and COLAR; CBS and
  VIAC joined to the later holder of VII, whose line ends as PARA).

:func:`settle` keeps one line a day. The security's main line runs back from
its latest ticker, each step to the ticker that ended last before the current
one started (within a week). A ticker off the main line that traded beside it
for more than a week, both with bars inside the overlap, becomes a security of
its own, with the tickers its own line ran back through. Every other overlap is trimmed: a start some source states wins, so
the earlier ticker ends the day before it; otherwise the later ticker starts
the day after the earlier one ends. An interval left with no days is dropped.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta

import polars as pl

#: Overlaps this short are a handover dated a few days apart, whatever traded.
HANDOVER = timedelta(days=7)
_ONE = timedelta(days=1)
_NEAR = date(1900, 1, 1)
_FAR = date(2100, 1, 1)
SPLIT_PREFIX = "SPLIT"


def _s(row: dict) -> date:
    return row["start_date"] or _NEAR


def _e(row: dict) -> date:
    return row["end_date"] or _FAR


def _overlap(a: dict, b: dict) -> tuple[date, date] | None:
    lo, hi = max(_s(a), _s(b)), min(_e(a), _e(b))
    return (lo, hi) if lo <= hi else None


def settle(
    attributes: pl.DataFrame,
    securities: pl.DataFrame,
    traded: Callable[[str, date, date], bool] | None,
) -> tuple[pl.DataFrame, pl.DataFrame, dict[str, int]]:
    """*attributes* and *securities* with no security on two regular tickers a day.

    Returns both and counts: ``trimmed``, ``dropped`` (intervals left empty) and
    ``split`` (lines that became securities of their own, with a provisional
    identifier :func:`~.ids.assign` replaces).
    """
    regular = attributes.filter(pl.col("line") == "regular")
    others = attributes.filter(pl.col("line") != "regular")
    counts = {"trimmed": 0, "dropped": 0, "split": 0}
    latest = dict(securities.select("security_id", "symbol").iter_rows())
    by_security: dict[str, list[dict]] = {}
    for row in regular.iter_rows(named=True):
        by_security.setdefault(row["security_id"], []).append(row)
    out: list[dict] = []
    new_securities: list[dict] = []
    described = {row["security_id"]: row for row in securities.iter_rows(named=True)}
    for security_id, rows in by_security.items():
        if len(rows) == 1 or not any(
            _overlap(a, b) for i, a in enumerate(rows) for b in rows[i + 1 :]
        ):
            out.extend(rows)
            continue
        main = _main_line(rows, latest.get(security_id))
        on_main = {id(row) for row in main}
        off = [row for row in rows if id(row) not in on_main]
        while off:
            # A side line: the latest ticker off the main line and the ones it ran back through.
            line = _main_line(off, None)
            off = [row for row in off if all(row is not item for item in line)]
            if not any(_side_by_side(row, m, traded) for row in line for m in main):
                continue
            counts["split"] += 1
            head = line[0]
            new_id = f"{SPLIT_PREFIX}{security_id}.{head['symbol']}"
            for row in line:
                row["security_id"] = new_id
            head["status"] = "listed" if head["end_date"] is None else "delisted"
            base = described.get(security_id, {})
            new_securities.append(
                {
                    **base,
                    "security_id": new_id,
                    "symbol": head["symbol"],
                    "name": head["name"],
                    "asset_type": head["asset_type"],
                    "exchange": head["exchange"],
                    "cik": None,  # the CIK described the security it was split from
                    "figi": None,
                    "share_class_figi": None,
                    "figi_source": None,
                    "active": head["end_date"] is None,
                    "delist_date": head["end_date"],
                }
            )
        kept = [row for row in rows if not row["security_id"].startswith(SPLIT_PREFIX)]
        out.extend(row for row in rows if row["security_id"].startswith(SPLIT_PREFIX))
        out.extend(_trim(kept, counts, traded, latest.get(security_id)))
    schema = attributes.schema
    settled = pl.concat([pl.DataFrame(out, schema=schema), others], how="vertical_relaxed").sort(
        "symbol", "start_date", nulls_last=False
    )
    if new_securities:
        securities = pl.concat(
            [securities, pl.DataFrame(new_securities, schema=securities.schema)],
            how="vertical_relaxed",
        )
    return settled, securities, counts


def _main_line(rows: list[dict], symbol: str | None) -> list[dict]:
    """The intervals from the latest back, each ending before the next one starts."""
    ordered = sorted(rows, key=lambda row: (_e(row), row["symbol"] == symbol, _s(row)))
    current = ordered[-1]
    line = [current]
    while current["start_date"] is not None:
        before = [
            row
            for row in rows
            if all(row is not item for item in line)
            and row["end_date"] is not None
            and row["end_date"] < current["start_date"] + HANDOVER
            and _s(row) < current["start_date"]
        ]
        if not before:
            break
        current = max(before, key=lambda row: (_e(row), _s(row)))
        line.append(current)
    return line


def _side_by_side(row: dict, other: dict, traded: Callable[[str, date, date], bool] | None) -> bool:
    found = _overlap(row, other)
    if found is None or traded is None:
        return False
    lo, hi = found
    if hi - lo <= HANDOVER:
        return False
    inner_lo, inner_hi = lo + HANDOVER, hi - HANDOVER
    if inner_lo > inner_hi:
        return False
    return traded(row["symbol"], inner_lo, inner_hi) and traded(other["symbol"], inner_lo, inner_hi)


def _trim(
    rows: list[dict],
    counts: dict[str, int],
    traded: Callable[[str, date, date], bool] | None,
    symbol: str | None,
) -> list[dict]:
    """*rows* of one security trimmed until no two overlap.

    Of two that are both still open, the one that traded since the later start
    (else the security's latest ticker) keeps the days.
    """
    rows = sorted(rows, key=lambda row: (_e(row), _s(row)))
    changed = True
    while changed:
        changed = False
        for i, earlier in enumerate(rows):
            for later in rows[i + 1 :]:
                if _overlap(earlier, later) is None:
                    continue
                if earlier["end_date"] is None:
                    since = max(_s(earlier), _s(later))

                    def rank(row: dict, since: date = since) -> tuple:
                        bars = traded is not None and traded(row["symbol"], since, _FAR)
                        return (bars, row["symbol"] == symbol, _s(row), row["symbol"])

                    loser, winner = sorted((earlier, later), key=rank)
                    if winner["start_date"] is None:
                        loser["end_date"] = loser["start_date"] = _NEAR  # left with no days
                    else:
                        loser["end_date"] = winner["start_date"] - _ONE
                    loser["status"] = "renamed"
                elif later["start_date"] is not None and (
                    earlier["start_date"] is None or later["start_date"] > earlier["start_date"]
                ):
                    earlier["end_date"] = later["start_date"] - _ONE
                    if earlier["status"] == "listed":
                        earlier["status"] = "renamed"
                else:
                    later["start_date"] = earlier["end_date"] + _ONE
                    later["start_basis"] = "stated"
                counts["trimmed"] += 1
                changed = True
                break
            if changed:
                break
        kept = [
            row
            for row in rows
            if (row["start_date"] is None or _e(row) >= row["start_date"])
            and not (row["start_date"] == _NEAR and row["end_date"] == _NEAR)
        ]
        counts["dropped"] += len(rows) - len(kept)
        rows = sorted(kept, key=lambda row: (_e(row), _s(row)))
    return rows


def involved(attributes: pl.DataFrame) -> list[str]:
    """The tickers of regular intervals that overlap another of their security's."""
    regular = attributes.filter(pl.col("line") == "regular").select(
        "symbol",
        "security_id",
        s=pl.col("start_date").fill_null(_NEAR),
        e=pl.col("end_date").fill_null(_FAR),
    )
    pairs = regular.join(regular, on="security_id", suffix="_b").filter(
        (pl.col("symbol") != pl.col("symbol_b"))
        & (pl.col("s") <= pl.col("e_b"))
        & (pl.col("s_b") <= pl.col("e"))
    )
    return sorted(set(pairs["symbol"]))
