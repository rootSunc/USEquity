"""Tickers another company took over from one day to the next.

When a merger, a spin-off or a change of classes gives a ticker to someone else
overnight, the directory knows only the later holder, and both companies end up
as one security: its history shows Randgold's $83 becoming Barrick's $13, and a
return of -84%. The jump is too small for :mod:`.breaks`, and no field of a
source says it, so each one here was read from the filing its accession names.

At a handover the ticker's interval is cut. From ``day`` it is the later
holder's, who also gets the intervals of the ticker it traded under until then
(``came_from``). Before ``day`` it is the earlier holder's: the security now
under ``became``, or a security of its own that ended.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import NamedTuple

import polars as pl

from usequity.datasets.securities import ids

DAY = timedelta(days=1)
#: How far a source may date the same change from the first session.
WINDOW = timedelta(days=7)


class Handover(NamedTuple):
    day: date
    symbol: str
    accession: str
    #: The ticker the later holder traded under until the session before.
    came_from: str | None = None
    #: The ticker the earlier holder traded under from *day*.
    became: str | None = None
    #: The earlier holder, when it ended.
    name: str | None = None
    cik: str | None = None


D = date.fromisoformat

# fmt: off
HANDOVERS = (
    Handover(D("2016-04-29"), "PNK", "0001193125-16-564256", name="Pinnacle Entertainment, Inc.", cik="0000356213"),
    Handover(D("2016-07-01"), "HTZ", "0001104659-16-131328", became="HRI"),
    Handover(D("2016-12-07"), "UA", "0001336917-16-000116", became="UAA"),
    Handover(D("2017-05-01"), "ETP", "0001193125-17-148980", came_from="SXL", name="Energy Transfer Partners, L.P.", cik="0001012569"),
    Handover(D("2017-06-19"), "AABA", "0001193125-20-046600", came_from="YHOO"),
    Handover(D("2017-12-05"), "DLPH", "0001193125-17-363912", became="APTV"),
    Handover(D("2019-01-02"), "GOLD", "0001193125-19-000759", came_from="ABX", name="Randgold Resources Limited", cik="0001175580"),
    Handover(D("2019-02-28"), "WES", "0001193125-19-058073", came_from="WGP", name="Western Gas Partners, LP", cik="0001414475"),
    Handover(D("2019-03-13"), "AM", "0001104659-19-014276", came_from="AMGP", name="Antero Midstream Partners LP", cik="0001598968"),
    Handover(D("2019-03-19"), "FOX", "0001193125-19-079034", became="TFCF"),
    Handover(D("2019-03-19"), "FOXA", "0001193125-19-079034", became="TFCFA"),
    Handover(D("2021-06-15"), "GRUB", "0001140361-21-020918", name="Grubhub Inc.", cik="0001594109"),
    Handover(D("2022-10-03"), "XPER", "0001193125-22-258605", became="ADEA"),
    Handover(D("2023-03-31"), "SAFE", "0001104659-23-041210", came_from="STAR", name="Safehold Inc.", cik="0001688852"),
)
# fmt: on


def apply(index: dict[str, dict], rows: list[dict], observed: pl.DataFrame) -> None:
    """Make every handover in *rows* (``security_attributes``) and *index* (``securities``).

    *observed* holds the runs of sessions each ticker traded. A handover the rows
    already show is left as it is, so this gives the same answer run again.
    """
    runs: dict[str, list[tuple[date, date]]] = {}
    for symbol, first, last in observed.select("symbol", "first", "last").iter_rows():
        runs.setdefault(symbol, []).append((first, last))
    for item in HANDOVERS:
        _apply(item, index, rows, runs)


def _apply(item: Handover, index: dict[str, dict], rows: list[dict], runs) -> None:
    day, eve = item.day, item.day - DAY
    regular = [r for r in rows if r["line"] == "regular"]

    def held(symbol: str, on: date, slack: timedelta = timedelta(0)) -> dict | None:
        found = [
            r
            for r in regular
            if r["symbol"] == symbol
            and (r["start_date"] or date.min) <= on + slack
            and (r["end_date"] or date.max) >= on
        ]
        return max(found, key=lambda r: r["start_date"] or date.min) if found else None

    later = held(item.symbol, day, WINDOW)
    run = next((r for r in runs.get(item.symbol, ()) if r[0] <= eve <= r[1] + WINDOW), None)
    if later is None:
        return
    owner = later["security_id"]
    source = held(item.came_from, eve) if item.came_from else None
    target = held(item.became, day, WINDOW) if item.became else None
    if item.became and target is None:
        return
    earlier = held(item.symbol, eve)
    done = earlier is not None and earlier is not later and earlier["security_id"] != owner
    if later["start_date"] is None or later["start_date"] < day:
        began, basis = later["start_date"], later["start_basis"]
    else:
        began, basis = (run[0] if run else None), "first_bar"
    later.update(start_date=day, start_basis="stated", basis="exchange")
    _take_over(item, index, rows, runs, owner, source)
    if done:
        # A stored earlier holder comes back dated to its last day or to the handover's.
        earlier.update(end_date=eve)
        return
    if run is None:
        return
    if target is not None:
        holder = target["security_id"]
        name = index[holder]["name"]
        if target["start_date"] is None or target["start_date"] > day:
            target.update(start_date=day, start_basis="stated")
    elif item.name:
        holder, name = ids.mint(item.symbol, str(began or "unknown")), item.name
        if holder in index:
            holder = ids.mint(item.symbol, str(began or "unknown"), str(day))
        index[holder] = {
            **dict.fromkeys(index[owner]),
            "security_id": holder,
            "symbol": item.symbol,
            "name": name,
            "asset_type": index[owner]["asset_type"],
            "type_basis": index[owner].get("type_basis"),
            "exchange": index[owner]["exchange"],
            "cik": item.cik,
            "active": False,
            "delist_date": day,
            "source": index[owner]["source"],
            "cik_check": "ok",
        }
    else:
        return
    rows.append(
        {
            **later,
            "security_id": holder,
            "name": name,
            "start_date": began,
            "start_basis": basis,
            "end_date": eve,
            "status": "renamed" if target is not None else "delisted",
        }
    )


def _take_over(item, index, rows, runs, owner: str, source: dict | None) -> None:
    """Give *owner* the ticker it came from, with every earlier one."""
    if item.came_from is None:
        return
    eve = item.day - DAY
    if source is None:
        run = next((r for r in runs.get(item.came_from, ()) if r[0] <= eve <= r[1] + WINDOW), None)
        if run is None:
            return
        base = next(r for r in rows if r["security_id"] == owner)
        rows.append(
            {
                **base,
                "symbol": item.came_from,
                "start_date": None,
                "start_basis": "unknown",
                "end_date": eve,
                "basis": "exchange",
                "status": "renamed",
            }
        )
        return
    source.update(end_date=eve, status="renamed")
    former = source["security_id"]
    if former == owner:
        return
    for row in rows:
        if row["security_id"] == former:
            row["security_id"] = owner
    gone = index.pop(former)
    # The reference list gave Yahoo an oil producer's CIK, which its name shows.
    if gone["cik"] and gone["cik_check"] == "ok":
        index[owner].update(cik=gone["cik"], cik_check=gone["cik_check"])
