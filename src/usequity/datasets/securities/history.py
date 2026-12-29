"""Reconcile dated listing evidence *after* current-directory identity assignment.

A rename feed also contains conversions, temporary tickers and changes into
a symbol now held by someone else. The current directory alone cannot decide
those. Corrections below require both an identified class and the historical
boundary. They are safe to replay and do not claim a ticker for all time.
"""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import date, timedelta

import polars as pl

from usequity.datasets.securities import described, handovers, ids, types, unowned

DAY = timedelta(days=1)
NEVER = date.max


def _conversions(index, rows):
    # The acquired instrument traded alongside its successor, not under
    # another name for the successor. Each has an independent terminal row.
    # SEC 0001104659-26-057200, 0001654954-25-013902 and Nasdaq ECA2025-680.
    for old, new, cut, sid, other, kind, cik, first in [
        (
            "CUK",
            "CCL",
            date(2026, 5, 7),
            "BBG001S5PL01",
            "BBG001SG8WT1",
            "ADRC",
            "0001125259",
            None,
        ),
        # Glacier issued one share for each of Guaranty's and kept its own ticker.
        (
            "GNTY",
            "GBCI",
            date(2025, 9, 30),
            "BBG001S6HGM5",
            None,
            "CS",
            "0001058867",
            None,
        ),
        (
            "ARBKL",
            "ARBK",
            date(2025, 12, 15),
            "BBG0127RP1C4",
            None,
            "BOND",
            "0001841675",
            date(2021, 9, 23),
        ),
    ]:
        parent = next(
            (
                r
                for r in rows
                if r["symbol"] == new and r["security_id"] == sid and r["start_date"] == cut + DAY
            ),
            None,
        )
        gone = next(
            (
                r
                for r in rows
                if r["symbol"] == old and r["security_id"] == sid and r["end_date"] == cut
            ),
            None,
        )
        if not parent or not gone:
            continue
        child = other or ids.mint(old, str(gone["start_date"]))
        if child in index or any(
            r["symbol"] == new
            and r is not parent
            and (r["end_date"] or NEVER) >= (first or date.min)
            and (r["start_date"] or date.min) <= cut
            for r in rows
        ):
            continue
        parent.update(
            start_date=first, start_basis="first_bar" if first else "unknown", basis="directory"
        )
        gone.update(security_id=child, asset_type=kind, status="delisted", basis="exchange")
        index[child] = dict(
            security_id=child,
            symbol=old,
            name=gone["name"],
            asset_type=kind,
            type_basis="name" if not other else "vendor",
            exchange=gone["exchange"],
            cik=cik,
            share_class_figi=other,
            figi_source="massive" if other else None,
            active=False,
            delist_date=cut,
            source="massive",
            cik_check="unknown",
        )


def _reuse(rows):
    # BTX was BioTime, Brooklyn ImmunoTherapeutics and then BlackRock.
    # SEC 0001493152-19-012036, 0001140361-21-011095, 0001140361-22-041399.
    # Use the first trading session, not the later rename processing date.
    fund, brook, bio = "BBG00ZSNML46", "BBG001S74KP5", "BBG001SCW8V3"

    def at(symbol, owner):
        matches = [r for r in rows if r["symbol"] == symbol and r["security_id"] == owner]
        return matches[0] if len(matches) == 1 else None

    ntn = at("NTN", brook) or at("NTN", fund)
    old, erna, life = at("BTX", brook), at("ERNA", brook), at("LCTX", bio)
    if not (ntn and old and erna and life and at("BIGZ", fund)):
        return
    if (
        ntn["end_date"] not in (date(2021, 3, 25), date(2021, 3, 28))
        or old["end_date"] != date(2022, 11, 14)
        or old["start_date"] not in (None, date(2021, 3, 29))
        or life["start_date"] != date(2010, 11, 3)
    ):
        return
    ntn.update(security_id=brook, basis="name_change", end_date=date(2021, 3, 25))
    wi = at("BTXw", brook)
    if wi and wi["end_date"] == date(2016, 1, 4):
        wi.update(security_id=bio)
    rows.append(
        dict(
            old,
            security_id=bio,
            name="BioTime, Inc.",
            asset_type="CS",
            exchange="XASE",
            start_date=life["start_date"],
            start_basis="stated",
            end_date=date(2019, 8, 11),
        )
    )
    life.update(start_date=date(2019, 8, 12), basis="name_change")
    old.update(
        start_date=date(2021, 3, 26),
        start_basis="stated",
        end_date=date(2022, 10, 16),
        name="Brooklyn ImmunoTherapeutics, Inc.",
        asset_type="CS",
        exchange="XASE",
    )
    erna.update(start_date=date(2022, 10, 17))


def _distribution_lines(rows, observed):
    # An ex-distribution line can carry an uppercase V or a completely
    # different symbol. A suffix alone (e.g. a regular share ending in V)
    # is insufficient. Require the directory name and a paired regular line.
    holders = defaultdict(list)
    by_symbol = defaultdict(list)
    runs = defaultdict(list)
    for symbol, start, end in observed.select("symbol", "first", "last").iter_rows():
        runs[symbol].append((start, end))
    for r in rows:
        holders[r["security_id"]].append(r)
        by_symbol[r["symbol"]].append(r)
    for group in holders.values():
        for r in group:
            title = (r["name"] or "").lower().replace("-", " ")
            if r["line"] != "regular" or not r["end_date"]:
                continue
            next_rows = [
                h
                for h in group
                if h["start_date"] == r["end_date"] + DAY and h["line"] == "regular"
            ]
            if len(next_rows) != 1:
                continue
            nxt = next_rows[0]
            # TORO also traded as TOROV for the days before a distribution.
            suffixed = r["symbol"] == nxt["symbol"] + "V"
            if "when issued" not in title and not suffixed:
                continue
            if nxt["asset_type"] in ("WARRANT", "RIGHT", "UNIT", "BOND"):
                continue
            # A prior issue may have traded years earlier under this name.
            start = next(
                (
                    a
                    for a, b in runs[nxt["symbol"]]
                    if a <= r["end_date"] and b >= nxt["start_date"]
                ),
                None,
            )
            if not start or not r["start_date"]:
                continue
            # The reference list can date the temporary line back to the listing.
            if start >= r["start_date"] and not (
                suffixed and r["end_date"] - start > timedelta(days=30)
            ):
                continue
            beside = [
                x
                for x in group
                if x is not nxt
                and x is not r
                and x["line"] == "regular"
                and (x["end_date"] or NEVER) >= start
                and (x["start_date"] or date.min) <= r["end_date"]
            ]
            # An earlier ticker recorded a few days past the change is the same line.
            late = all(
                (x["start_date"] or date.min) < start
                and (x["end_date"] or NEVER) <= start + timedelta(days=7)
                for x in beside
            )
            if len(by_symbol[nxt["symbol"]]) != 1 or not late:
                continue
            for x in beside:
                x.update(end_date=start - DAY)
            r.update(line="when_issued")
            nxt.update(start_date=start, start_basis="first_bar", basis="directory")


def _first_sessions(rows, observed):
    """Start a new ticker on its first session, where a source dates the change later.

    Name changes are often dated a day late, and a merged SPAC's by weeks, which
    leaves the first bars under the new ticker with no owner and stretches one
    return across them. The new ticker must begin trading within a week after
    the old one stops, with no trade under it for half a year before.
    """
    runs = defaultdict(list)
    for symbol, start, end in observed.select("symbol", "first", "last").iter_rows():
        runs[symbol].append((start, end))
    holders = defaultdict(list)
    by_symbol = defaultdict(list)
    for r in rows:
        if r["line"] == "regular":
            holders[r["security_id"]].append(r)
            by_symbol[r["symbol"]].append(r)
    for group in holders.values():
        ordered = sorted(group, key=lambda r: r["start_date"] or date.min)
        for old, new in zip(ordered, ordered[1:], strict=False):
            if old["symbol"] == new["symbol"] or not old["end_date"] or not new["start_date"]:
                continue
            floor = old["start_date"] or date.min
            stops = [b for a, b in runs[old["symbol"]] if floor <= b <= new["start_date"]]
            if not stops:
                continue
            last = max(stops)
            if any(a <= last + DAY <= b for a, b in runs[old["symbol"]]):
                continue
            starts = [
                a
                for a, b in runs[new["symbol"]]
                if last < a < new["start_date"] <= b and a - last <= timedelta(days=7)
            ]
            if not starts or any(
                r is not new
                and (r["start_date"] or date.min) < new["start_date"]
                and (r["end_date"] or NEVER) >= starts[0]
                for r in by_symbol[new["symbol"]]
            ):
                continue
            old.update(end_date=min(old["end_date"], starts[0] - DAY))
            new.update(start_date=starts[0], start_basis="first_bar")


def _taken_over(rows, evidence):
    """Give a ticker's new holder the first session the sources leave with its former one.

    CHFC took over TCF on 2019-08-01, and the change is dated 08-02. The old
    ticker had stopped the session before, and the price says whose bar it is:
    within 10% of the old ticker's last close, and at least three times as far
    from the former holder's. Returns how many bars moved.
    """
    holders = defaultdict(list)
    by_symbol = defaultdict(list)
    for r in rows:
        if r["line"] == "regular":
            holders[r["security_id"]].append(r)
            by_symbol[r["symbol"]].append(r)
    handed = []
    for group in holders.values():
        ordered = sorted(group, key=lambda r: r["start_date"] or date.min)
        for old, new in zip(ordered, ordered[1:], strict=False):
            if old["symbol"] == new["symbol"] or not new["start_date"]:
                continue
            handed += [
                (old, new, former)
                for former in by_symbol[new["symbol"]]
                if former["security_id"] != new["security_id"]
                and former["end_date"] == new["start_date"] - DAY == old["end_date"]
            ]
    if not handed:
        return 0
    closes = defaultdict(dict)
    asked = {r["symbol"] for old, new, _ in handed for r in (old, new)}
    for symbol, day, close in (
        evidence.bars(asked).select("symbol", "trade_date", "close").iter_rows()
    ):
        closes[symbol][day] = close
    moved = 0
    for old, new, former in handed:
        cut = new["start_date"]
        before = [d for d in closes[old["symbol"]] if (old["start_date"] or date.min) <= d < cut]
        if not before:
            continue
        last = max(before)
        between = [d for d in closes[new["symbol"]] if last < d < cut]
        earlier = [
            d for d in closes[new["symbol"]] if (former["start_date"] or date.min) <= d <= last
        ]
        if len(between) != 1 or not earlier or cut - last > timedelta(days=7):
            continue
        day, quote = between[0], closes[new["symbol"]]
        prices = (quote[day], closes[old["symbol"]][last], quote[max(earlier)])
        if min(prices) <= 0:
            continue
        own, theirs = (abs(math.log(prices[0] / price)) for price in prices[1:])
        if own > math.log(1.1) or theirs < max(3 * own, math.log(1.1)):
            continue
        for r in (old, former):
            r.update(end_date=day - DAY)
        new.update(start_date=day, start_basis="first_bar")
        moved += 1
    return moved


def reconcile(
    securities: pl.DataFrame,
    history: pl.DataFrame,
    *,
    first: dict[str, date],
    observed: pl.DataFrame,
    listings: dict[str, list[tuple[date, dict]]],
    evidence: unowned.Evidence | None = None,
    counts: dict[str, int] | None = None,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Recover former owners only within observed runs of positive volume.

    A dated share-class FIGI must be unique throughout the run. Never
    extrapolate across an owner boundary or attach overlapping regular
    lines to a class. A final observation is not a delisting announcement.
    With *evidence*, bars still without a security then go to whoever dated
    sources say held the ticker (:mod:`.unowned`), and a security the reference
    list no longer describes gets the description it had then
    (:mod:`.described`); *counts* gets how.
    """
    index = {r["security_id"]: r for r in securities.iter_rows(named=True)}
    rows = history.to_dicts()
    _conversions(index, rows)
    _reuse(rows)
    handovers.apply(index, rows, observed)
    _separate_warrant(index, rows, observed, listings)
    _restore_class(index, rows, observed, listings)
    # SEC 0001362705-23-000097. SNMP resumed trading under the same
    # name on July 31. The temporary D suffix has no separate listing.
    snmp = [r for r in rows if r["symbol"] == "SNMP"]
    if len(snmp) == 2 and "SNMPD" not in first:
        earlier, later = sorted(snmp, key=lambda r: r["start_date"] or date.min)
        old = earlier["security_id"]
        if (
            later["security_id"] == "BBG001SPWJZ6"
            and later["start_date"] == date(2023, 7, 18)
            and earlier["end_date"] == date(2023, 7, 17)
            and sorted(r["symbol"] for r in rows if r["security_id"] == old) == ["SNMP", "SNMPD"]
        ):
            later.update(start_date=earlier["start_date"], start_basis=earlier["start_basis"])
            rows = [r for r in rows if r["security_id"] != old]
            del index[old]
    _distribution_lines(rows, observed)
    _first_sessions(rows, observed)
    holders = defaultdict(list)
    names = defaultdict(list)
    for r in rows:
        holders[r["security_id"]].append(r)
        names[r["symbol"]].append(r)

    def overlaps(r, start, end):
        return (r["start_date"] or date.min) <= end and (r["end_date"] or NEVER) >= start

    for symbol, start, end, following in (
        observed.select("symbol", "first", "last", "following").sort("symbol", "first").iter_rows()
    ):
        samples = [row for day, row in listings.get(symbol, ()) if start <= day <= end]
        if not samples:
            continue
        row = samples[-1]
        figi = row.get("share_class_figi")
        if any(
            x.get("share_class_figi") != figi or x.get("cik") != row.get("cik") for x in samples
        ):
            continue
        if not ids.is_figi(figi) or len(figi) != 12:
            # A ticker plus a CIK does not distinguish simultaneous share
            # classes. Only allow the non-FIGI fallback for a verified
            # historical issuer with an unequivocally different successor.
            if (
                (symbol, row.get("cik"), end)
                not in {
                    ("ZINC", "0001086762", date(2016, 2, 10)),
                    ("PRE", "0000911421", date(2016, 3, 17)),
                    ("SNDK", "0001000180", date(2016, 5, 11)),
                }
                or not following
                or figi
            ):
                continue
            figi = ids.mint(symbol, str(start))
        owners = [r for r in names[symbol] if overlaps(r, start, end)]
        if any(r["security_id"] == figi or r["line"] != "regular" for r in owners):
            continue
        # A current-only ticker can conceal an entirely different issuer
        # before a multi-month absence. Require the directory to identify
        # the later owner as well and the two identifiers to differ.
        if owners:
            if len(owners) != 1 or not following or following <= end:
                continue
            owner = owners[0]
            if (
                owner["end_date"] is not None
                or owner["basis"] != "directory"
                or owner["start_basis"] == "stated"
                or not overlaps(owner, following, following)
            ):
                continue
            successor = index[owner["security_id"]]
            if (
                not successor.get("active")
                or not successor.get("share_class_figi")
                or successor["share_class_figi"] == figi
            ):
                continue
            if any(overlaps(r, following, NEVER) and r is not owner for r in names[symbol]):
                continue
        if any(r["line"] == "regular" and overlaps(r, start, end) for r in holders[figi]):
            continue
        if figi in index:
            record = index[figi]
            if record.get("cik") and row.get("cik") and record["cik"] != row["cik"]:
                continue
            if record["delist_date"] and end > record["delist_date"]:
                continue
            if record["symbol"] != symbol and not any(
                r["start_date"] and r["start_date"] > end for r in holders[figi]
            ):
                continue
        else:
            if not row.get("name") or not row.get("primary_exchange"):
                continue
            index[figi] = dict(
                security_id=figi,
                symbol=symbol,
                name=row["name"],
                asset_type=row.get("type"),
                type_basis="vendor" if row.get("type") else None,
                exchange=row["primary_exchange"],
                cik=row.get("cik"),
                figi=row.get("composite_figi"),
                share_class_figi=row.get("share_class_figi"),
                figi_source="massive" if ids.is_figi(figi) else None,
                active=False,
                delist_date=None,
                source="massive",
                cik_check="unknown",
            )
            if not row.get("type"):
                inferred = types.infer(pl.DataFrame([index[figi]], schema=securities.schema))
                index[figi] = inferred.row(0, named=True)
        if owners:
            owners[0].update(start_date=following, start_basis="first_bar")
        h = dict(
            symbol=symbol,
            start_date=start,
            end_date=end,
            security_id=figi,
            name=row.get("name"),
            asset_type=row.get("type") or index[figi]["asset_type"],
            exchange=row.get("primary_exchange"),
            basis="dated_directory",
            start_basis="first_bar",
            line="regular",
            status="renamed" if index[figi]["symbol"] != symbol else "delisted",
        )
        rows.append(h)
        holders[figi].append(h)
        names[symbol].append(h)
    # Nasdaq suspension followed the bankruptcy petition. A separate
    # September cancellation (SEC 0001193125-23-247428) settled the shares.
    # SEC 0000911421-16-000117 and 0001193125-16-588382 confirm the
    # closing dates for the original PRE and SNDK common shares.
    for sid, symbol, last, day in (
        ("BBG001S720V4", "BBBY", date(2023, 5, 2), date(2023, 5, 3)),
        ("USFD0C17920B", "PRE", date(2016, 3, 17), date(2016, 3, 18)),
        ("US5C5CB1A599", "SNDK", date(2016, 5, 11), date(2016, 5, 12)),
    ):
        for h in holders.get(sid, []):
            if h["symbol"] == symbol and h["end_date"] == last:
                index[sid]["delist_date"] = day
    if evidence is not None:
        parted = described.part(index, rows, listings, evidence)
        found = unowned.assign(
            index,
            rows,
            listings=listings,
            evidence=evidence,
            schema=history.schema,
            since=min(first.values(), default=None),
        )
        found["first_session"] = _taken_over(rows, evidence)
        found["parted"] = parted
        found["described"] = described.describe(index, rows, listings, evidence)
        if counts is not None:
            counts.update(found)
    names = defaultdict(list)
    for r in rows:
        names[r["symbol"]].append(r)
    for symbol, spans in names.items():
        ordered = sorted(spans, key=lambda r: r["start_date"] or date.min)
        if any(
            (a["end_date"] or NEVER) >= (b["start_date"] or date.min)
            for a, b in zip(ordered, ordered[1:], strict=False)
        ):
            raise ValueError(f"Overlapping owners for {symbol}")
    return (
        pl.DataFrame(list(index.values()), schema=securities.schema).sort("security_id"),
        pl.DataFrame(rows, schema=history.schema).sort("symbol", "start_date"),
    )


def _restore_class(index, rows, observed, listings):
    """Do not give a retired class's FIGI to a different issuer reusing the ticker.

    The latest directory can lack a share-class FIGI while an earlier rename
    donated the prior owner's. Require dated corroboration of *both* issuers.
    """
    for key, prior in list(index.items()):
        figi = prior.get("share_class_figi")
        if not figi or key == figi or prior.get("active") or not prior.get("delist_date"):
            continue
        current = index.get(figi)
        if not current or current.get("share_class_figi") or not current.get("active"):
            continue
        symbol = prior["symbol"]
        if (
            current["symbol"] != symbol
            or not current.get("cik")
            or not prior.get("cik")
            or current["cik"] == prior["cik"]
        ):
            continue
        end = prior["delist_date"]
        evidence = listings.get(symbol, [])
        if not any(
            d <= end and x.get("cik") == prior["cik"] and x.get("share_class_figi") == figi
            for d, x in evidence
        ):
            continue
        later = observed.filter(pl.col("symbol") == symbol, pl.col("first") > end)
        if later.height != 1:
            continue
        start = later["first"][0]
        if not any(
            start <= d <= later["last"][0] and x.get("cik") == current["cik"] for d, x in evidence
        ):
            continue
        if any(
            r["security_id"] == figi and r["symbol"] != symbol and (r["end_date"] or NEVER) >= end
            for r in rows
        ):
            continue
        new = [
            r
            for r in rows
            if r["security_id"] == figi and r["symbol"] == symbol and r["end_date"] is None
        ]
        if len(new) != 1:
            continue
        identity = ids.mint(symbol, str(start))
        if identity in index:
            continue
        index[identity] = dict(current, security_id=identity, figi_source=None)
        new[0].update(
            security_id=identity, start_date=start, start_basis="first_bar", basis="directory"
        )
        index[figi] = dict(prior, security_id=figi, figi_source="massive")
        del index[key]
        for r in rows:
            if r["security_id"] == key:
                r.update(security_id=figi)


def _separate_warrant(index, rows, observed, listings):
    """FATBW expired while the same issuer's Class A shares continued trading."""
    sid = "BBG00HCX5WF4"
    positions = {r["symbol"]: r for r in rows if r["security_id"] == sid}
    if not {"FATAV", "FATBW", "FAT"} <= positions.keys():
        return
    temp, warrant, common = (positions[x] for x in ("FATAV", "FATBW", "FAT"))
    if warrant["asset_type"] != "WARRANT" or common["start_date"] != date(2025, 10, 14):
        return
    evidence = {
        day: rec for day, rec in listings.get("FAT", []) if rec.get("share_class_figi") == sid
    }
    dates = [
        r
        for d, r in listings.get("FATBW", [])
        if d in evidence
        and r.get("type") == "WARRANT"
        and r.get("cik") == "0001705012"
        and r.get("composite_figi") == "BBG00VYKWTG3"
    ]
    if not dates:
        return
    intervals = {
        ticker: [
            (a, b)
            for sym, a, b in observed.select("symbol", "first", "last").iter_rows()
            if sym == ticker
        ]
        for ticker in ("FAT", "FATBW")
    }
    if any(len(x) != 1 for x in intervals.values()):
        return
    ((start, end),) = intervals["FATBW"]
    ((first, last),) = intervals["FAT"]
    if not first < start < end < common["start_date"] <= last:
        return
    code = ids.mint("FATBW", str(start))
    if code in index:
        return
    index[code] = dict(
        security_id=code,
        symbol="FATBW",
        name=warrant["name"],
        asset_type="WARRANT",
        type_basis="vendor",
        exchange=warrant["exchange"],
        cik="0001705012",
        figi=dates[-1]["composite_figi"],
        figi_source="massive",
        active=False,
        delist_date=None,
        source="massive",
        cik_check="unknown",
    )
    temp.update(line="when_issued")
    common.update(start_date=first, start_basis="first_bar", basis="directory")
    warrant.update(
        security_id=code,
        start_date=start,
        start_basis="first_bar",
        end_date=end,
        basis="dated_directory",
        status="delisted",
    )
