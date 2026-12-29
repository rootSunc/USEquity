"""Describe a security as the directory did under the last ticker it traded under.

The reference list keeps one record per ticker, so a security that left its
ticker to someone else has none for it: AKTS, renamed AKTSQ in bankruptcy,
would have no name and no FIGI, and Luminar (LAZR, then LAZRQ) would keep the
name of the shell it merged with. The reference list as of a past day still
says who traded. Its last answer inside the security's last interval with bars
describes the security, unless the list has a record of that interval or a
later one. The FIGI becomes the security's only where no other security has it,
by its own record or on its own days: iPath's first and second VXX notes stay two.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from datetime import date

from usequity.datasets.securities import ids
from usequity.datasets.securities.ciks import words
from usequity.datasets.securities.unowned import (
    NEAR,
    NEVER,
    Evidence,
    _classes,
    _covers,
    _described,
    _Lines,
    _Stretch,
)


def _asked(
    index: dict[str, dict], rows: list[dict], listings: dict, evidence: Evidence
) -> Iterator[tuple[str, dict, _Stretch]]:
    """Each security no record describes since its last bar, that interval, and its bars there."""
    held = defaultdict(list)
    for row in rows:
        if row["line"] == "regular":
            held[row["security_id"]].append(row)
    since = {}
    for key, own in held.items():
        own.sort(key=lambda row: (row["end_date"] or NEVER, row["start_date"] or date.min))
        named = max((n for n, row in enumerate(own, 1) if row["name"]), default=0)
        after = own[named:]
        if not index[key].get("active") and any(row["symbol"] in listings for row in after):
            since[key] = after
    lines = _Lines(index, rows, evidence)
    lines.load(row["symbol"] for after in since.values() for row in after)
    for key, after in sorted(since.items()):
        for row in reversed(after):
            days = [day for day in lines.days[row["symbol"]] if _covers(row, day)]
            if days:
                records = [x for x in listings.get(row["symbol"], ()) if _covers(row, x[0])]
                if records:
                    yield key, row, _Stretch(row["symbol"], days, 0.0, 0.0, records)
                break


def _another_company(earlier: _Stretch, later: _Stretch) -> bool:
    """Whether two registrants, with no class or name in common, had the ticker."""
    ours, theirs = (
        {key: set(side.said(key)) for key in ("cik", "share_class_figi")}
        for side in (earlier, later)
    )
    if not ours["cik"] or not theirs["cik"] or any(ours[key] & theirs[key] for key in ours):
        return False
    return words(earlier.records[-1][1].get("name")) != words(later.records[0][1].get("name"))


def part(index: dict[str, dict], rows: list[dict], listings: dict, evidence: Evidence) -> int:
    """Start such an interval after an earlier company of the ticker; returns how many.

    HLTH was Nobilis until 2019 and Cue Health from 2021. No source dates a
    change between them, so one interval had both, and Cue's description is not
    Nobilis's. The days given up go to whoever :func:`.unowned.assign` finds.
    """
    parted = 0
    for key, row, item in list(_asked(index, rows, listings, evidence)):
        if any(
            r["security_id"] == key
            and r["line"] == "regular"
            and (r["start_date"] or date.min) < (row["start_date"] or date.min)
            for r in rows
        ):
            continue  # it came to the ticker from another: a change dates its start
        for before, day in reversed(list(zip(item.days, item.days[1:], strict=False))):
            if day - before <= NEAR:
                continue
            earlier, later = (
                _Stretch(item.symbol, [day], 0.0, 0.0, [x for x in item.records if on(x[0])])
                for on in (day.__gt__, day.__le__)
            )
            if _another_company(earlier, later):
                row.update(start_date=day, start_basis="first_bar")
                parted += 1
                break
    return parted


def describe(index: dict[str, dict], rows: list[dict], listings: dict, evidence: Evidence) -> int:
    """Give each such security the directory's last description of it; returns how many."""
    found = list(_asked(index, rows, listings, evidence))
    if not found:
        return 0
    classes = _classes(index, rows, listings)
    composites = {record["figi"] for record in index.values() if record.get("figi")}
    for key, row, item in found:
        record, stated = index[key], item.records[-1][1]
        new = _described(key, row["symbol"], stated, None, {})
        row.update({name: new[name] for name in ("name", "asset_type", "exchange")})
        if not record.get("name"):
            record["delist_date"] = None  # a last observation is not a delisting announcement
        taken = ["name", "exchange"]
        if new["asset_type"]:
            taken += ["asset_type", "type_basis"]
        if new["cik"] and new["cik"] not in (record.get("cik"), record.get("vendor_cik")):
            taken += ["cik", "cik_check"]
            record["vendor_cik"] = None
        record.update({name: new[name] for name in taken if new[name]})
        if record.get("share_class_figi"):
            continue
        # The class of another security, or of two, leaves this one its name only.
        figi = next(
            (
                x["share_class_figi"]
                for _, x in reversed(item.records)
                if x.get("share_class_figi") and x.get("cik") == stated.get("cik")
            ),
            None,
        )
        named = ids.is_figi(figi) and len(figi) == 12
        if named and classes.get(figi) != key:
            continue
        if new["figi"] not in composites:
            record["figi"] = record.get("figi") or new["figi"]
        if not named:
            continue
        record.update(security_id=figi, share_class_figi=figi, figi_source="massive")
        index[figi] = index.pop(key)
        for other in rows:
            if other["security_id"] == key:
                other["security_id"] = figi
    return len(found)
