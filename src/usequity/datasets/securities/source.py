from __future__ import annotations

import json
import re
from bisect import bisect_left
from collections.abc import Callable
from dataclasses import replace
from datetime import date, timedelta

import polars as pl
from equitylake_core.raw import RawArchive
from equitylake_core.raw_store import RawArchiveError
from equitylake_core.source import Fetcher, gather

from usequity.datasets.securities import ids, overlaps, types, when_issued
from usequity.datasets.securities.build import FLOOR, Rename, Ticker, build
from usequity.datasets.securities.vendors.alpaca import NameChanges
from usequity.datasets.securities.vendors.massive import ReferenceList
from usequity.datasets.securities.vendors.openfigi import FigiLookup, choose, same_name
from usequity.sources import alpaca, massive, openfigi

#: Alpaca has no name change before this.
FIRST_NAME_CHANGE = date(2010, 1, 1)

SECURITIES_SCHEMA = {
    "security_id": pl.String,
    "symbol": pl.String,
    "name": pl.String,
    "asset_type": pl.String,
    "exchange": pl.String,
    "cik": pl.String,
    "figi": pl.String,
    "share_class_figi": pl.String,
    "figi_source": pl.String,
    "active": pl.Boolean,
    "delist_date": pl.Date,
    "source": pl.String,
    "cik_check": pl.String,
    "vendor_cik": pl.String,
    "type_basis": pl.String,
}
ATTRIBUTES_SCHEMA = {
    "symbol": pl.String,
    "start_date": pl.Date,
    "end_date": pl.Date,
    "security_id": pl.String,
    "name": pl.String,
    "asset_type": pl.String,
    "exchange": pl.String,
    "basis": pl.String,
    "start_basis": pl.String,
    "status": pl.String,
    "line": pl.String,
}


def ticker(record: dict) -> Ticker:
    """A record of Massive's reference list."""
    delisted = record.get("delisted_utc")
    return Ticker(
        symbol=record["ticker"],
        name=record.get("name"),
        type=record.get("type"),
        exchange=record.get("primary_exchange"),
        cik=record.get("cik"),
        figi=record.get("composite_figi"),
        share_class_figi=record.get("share_class_figi"),
        active=bool(record.get("active")),
        delisted=date.fromisoformat(delisted[:10]) if delisted else None,
        figi_source=massive.NAME if record.get("share_class_figi") else None,
    )


#: Tickers OpenFIGI is asked about: the lake's plain spelling, not a vendor's suffix codes.
_LOOKUP = re.compile(r"^[A-Z]+(\.[A-Z]+)?$")


def saved_figis(archive: RawArchive, symbols: set[str]) -> dict[str, list[tuple[date, list[dict]]]]:
    """What OpenFIGI said of *symbols* in earlier answers, and when, newest first.

    A candidate names its own ticker, in OpenFIGI's spelling (``BRK/B``).
    """
    found: dict[str, list[tuple[date, list[dict]]]] = {}
    entries = [entry for _, entry in archive.store.sidecars("mapping", openfigi.NAME)]
    for entry in sorted(entries, key=lambda entry: entry["captured_at"], reverse=True):
        if entry.get("response_status") != 200:
            continue
        try:
            answers = json.loads(archive.body(openfigi.NAME, entry))
        except (OSError, RawArchiveError, ValueError):
            continue
        day = date.fromisoformat(entry["captured_at"][:10])
        for answer in answers if isinstance(answers, list) else []:
            by_ticker: dict[str, list[dict]] = {}
            for item in answer.get("data") or []:
                symbol = (item.get("ticker") or "").replace("/", ".")
                if symbol in symbols:
                    by_ticker.setdefault(symbol, []).append(item)
            for symbol, items in by_ticker.items():
                found.setdefault(symbol, []).append((day, items))
    return found


def fill_figis(
    fetcher: Fetcher,
    tickers: list[Ticker],
    previous: pl.DataFrame | None = None,
    progress: Callable[[str], None] = lambda _line: None,
) -> tuple[list[Ticker], list[str]]:
    """*tickers* with the share-class FIGIs their vendor left out, from OpenFIGI; and notes.

    An earlier build's answer is kept while the ticker's name is the same, so
    a weekly rebuild asks only about the rest: its FIGI, or for a delisted
    ticker that it has none (``figi_source`` openfigi without a FIGI); an
    active ticker without one is asked again. A batch that fails leaves its
    tickers without a FIGI until the next build.

    OpenFIGI knows a security by its last ticker only, and the stored table
    keeps a renamed security under its new one. A ticker still without a FIGI
    therefore gets the one an archived answer gave it under the same name while
    it was listed. A later answer is about a later holder: the KCAC of 2026 is
    not the one that became WBX in 2021, though both are Kensington's.
    """
    kept: dict[tuple[str, str | None], tuple[str, str | None]] = {}
    if previous is not None and "figi_source" in previous.columns:
        for row in previous.filter(pl.col("figi_source") == openfigi.NAME).iter_rows(named=True):
            kept[(row["symbol"], row["name"])] = (row["share_class_figi"], row["figi"])
    filled, ask = [], []
    for record in tickers:
        answer = kept.get((record.symbol, record.name))
        if record.share_class_figi is None and answer is not None and answer[0] is None:
            if record.active:
                ask.append(record.symbol)
            else:
                record = replace(record, figi_source=openfigi.NAME)
        elif record.share_class_figi is None and answer is not None:
            share_class, composite = answer
            record = replace(
                record,
                share_class_figi=share_class,
                figi=record.figi or composite,
                figi_source=openfigi.NAME,
            )
        elif record.share_class_figi is None and _LOOKUP.match(record.symbol):
            ask.append(record.symbol)
        filled.append(record)
    if not ask:
        return _from_archive(fetcher, filled), []
    policy = fetcher.policies.get(openfigi.NAME)
    keyed = policy is not None and openfigi.KEY_HEADER in policy.headers
    size = openfigi.KEYED_JOBS if keyed else openfigi.JOBS
    progress(f"openfigi: {len(ask):,} tickers in {(len(ask) + size - 1) // size:,} requests")
    gaps = pl.DataFrame({"period": [""] * len(ask), "entity": ask})
    gathered = gather(fetcher, FigiLookup(keyed=keyed), gaps)
    failed = sum(len(exc.request.cells) for exc in gathered.failed)
    found: dict[str, list[dict]] = {}
    if not gathered.rows.is_empty():
        for row in gathered.rows.iter_rows(named=True):
            candidates = found.setdefault(row["symbol"], [])
            if row["share_class_figi"]:
                candidates.append(
                    {
                        "name": row["name"],
                        "shareClassFIGI": row["share_class_figi"],
                        "compositeFIGI": row["figi"],
                    }
                )
    chosen = 0
    for at, record in enumerate(filled):
        if record.symbol not in found or record.share_class_figi is not None:
            continue
        match = choose(record.name, found[record.symbol])
        if match is None:
            filled[at] = replace(record, figi_source=openfigi.NAME)
        else:
            chosen += 1
            filled[at] = replace(
                record,
                share_class_figi=match[0],
                figi=record.figi or match[1],
                figi_source=openfigi.NAME,
            )
    notes = [f"openfigi: a FIGI for {chosen:,} of {len(ask):,} tickers without one"]
    if failed:
        notes.append(f"openfigi: {failed:,} tickers not looked up (requests failed)")
    return _from_archive(fetcher, filled), notes


def _from_archive(fetcher: Fetcher, tickers: list[Ticker]) -> list[Ticker]:
    """*tickers* with the FIGIs only an earlier OpenFIGI answer has."""
    archive = getattr(fetcher, "archive", None)
    lacking = {
        record.symbol
        for record in tickers
        if record.share_class_figi is None and _LOOKUP.match(record.symbol)
    }
    if not lacking or not isinstance(archive, RawArchive):
        return tickers
    saved = saved_figis(archive, lacking)
    filled = []
    for record in tickers:
        if record.share_class_figi is None:
            matches = (
                choose(record.name, items)
                for day, items in saved.get(record.symbol, [])
                if record.active or (record.delisted is not None and day <= record.delisted)
            )
            match = next((match for match in matches if match is not None), None)
            if match is not None:
                record = replace(
                    record,
                    share_class_figi=match[0],
                    figi=record.figi or match[1],
                    figi_source=openfigi.NAME,
                )
        filled.append(record)
    return filled


#: Delisting dates this close apart are one record the list still has.
_SAME_EVENT = timedelta(days=7)


def retired_records(known: pl.DataFrame | None, tickers: list[Ticker]) -> list[Ticker]:
    """Delisted securities of the stored table that the list no longer has.

    The list keeps one record per ticker, so when a ticker is reused its
    earlier holder drops out (Horizon Global as HZN, Ansys as ANSS). A stored
    delisted security is kept while the list has nothing of it: no record of
    its ticker that is the same (share-class FIGI or CIK where both have one,
    else name) or delisted the same week, and none under another ticker with
    its FIGI or CIK and its name (Audacy as AUDAQ). An active record needs the
    name as well as the CIK: the list gives a sponsor's new company the CIK of
    its last one (Inflection Point as IPXXU).
    """
    if known is None or known.is_empty():
        return []
    listed: dict[str, list[Ticker]] = {}
    for record in tickers:
        listed.setdefault(record.symbol, []).append(record)

    def same(row: dict, record: Ticker) -> bool:
        if row["share_class_figi"] and record.share_class_figi:
            return row["share_class_figi"] == record.share_class_figi
        if row["cik"] and record.cik and (row["cik"] != record.cik or not record.active):
            return row["cik"] == record.cik
        return named_alike(row["name"], record.name)

    def still_listed(row: dict, record: Ticker) -> bool:
        return same(row, record) or (
            record.delisted is not None and abs(record.delisted - row["delist_date"]) <= _SAME_EVENT
        )

    by_id: dict[str, list[Ticker]] = {}
    for record in tickers:
        for key in {record.share_class_figi, record.cik} - {None}:
            by_id.setdefault(key, []).append(record)

    def named_alike(a: str | None, b: str | None) -> bool:
        return same_name(a, b) and same_name(b, a)

    def elsewhere(row: dict) -> bool:
        """Listed under another ticker: same FIGI or CIK, and the same name."""
        keys = {row["share_class_figi"], row["cik"]} - {None}
        return any(
            named_alike(row["name"], record.name) for key in keys for record in by_id.get(key, [])
        )

    kept = []
    # A row without a name came from no record (an earlier holder, a chain of
    # name changes): the build derives it again.
    stored = known.filter(
        ~pl.col("active") & pl.col("delist_date").is_not_null() & pl.col("name").is_not_null()
    )
    for row in stored.iter_rows(named=True):
        if (
            row["delist_date"] < FLOOR
            or elsewhere(row)
            or any(still_listed(row, record) for record in listed.get(row["symbol"], []))
        ):
            continue
        kept.append(
            Ticker(
                row["symbol"],
                row["name"],
                row["asset_type"],
                exchange=row["exchange"],
                cik=row["cik"],
                figi=row["figi"],
                share_class_figi=row["share_class_figi"],
                active=False,
                delisted=row["delist_date"],
                figi_source=row.get("figi_source"),
            )
        )
    return kept


def rename(record: dict) -> Rename:
    """A name change as Alpaca reports it."""
    return Rename(
        record["old_symbol"], record["new_symbol"], date.fromisoformat(record["process_date"])
    )


def _records(fetcher: Fetcher, source) -> list[dict]:
    """The rows of one gathered source. A failed page fails the build."""
    gaps = pl.DataFrame({"period": ["write"], "entity": [""]})
    gathered = gather(fetcher, source, gaps)
    if gathered.failed:
        raise gathered.failed[0]
    return gathered.rows.to_dicts() if not gathered.rows.is_empty() else []


def fetch(
    fetcher: Fetcher,
    today: date,
    previous: pl.DataFrame,
    *,
    renames: bool | None = None,
    traded: Callable[[list[str]], Callable[[str, date, date], bool]] | None = None,
    figis: bool | None = None,
    known: pl.DataFrame | None = None,
    listed: tuple[dict[str, date], date | None] | None = None,
    aliases: pl.DataFrame | None = None,
    refine: Callable[[pl.DataFrame, pl.DataFrame], tuple[pl.DataFrame, pl.DataFrame]] | None = None,
    progress: Callable[[str], None] = lambda _line: None,
    notes: list[str] | None = None,
) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    """``securities``, ``security_attributes`` and ``security_aliases`` from the reference
    list and every name change.

    About forty paced requests to Massive, a few minutes on the free plan.
    *renames* says whether to ask Alpaca for name changes, *figis* whether to
    ask OpenFIGI for the FIGIs Massive leaves out; left out, each is asked
    when the fetcher may ask it. *known* is the stored ``securities``, whose
    OpenFIGI answers are reused. *listed* is each ticker's first stored bar
    and the lake's first session (:func:`first_bars`), which date listings.
    *refine* takes and gives ``securities`` and ``security_attributes`` before
    identifiers are final (the step checks CIKs and cuts breaks there).
    *aliases* are the stored ``security_aliases``; identifiers *previous* used
    that no security has now are added to them (:func:`~.ids.assign`).
    Notes on what OpenFIGI did go to *notes*.
    """
    if renames is None:
        renames = alpaca.NAME in fetcher.policies
    if figis is None:
        figis = openfigi.NAME in fetcher.policies
    tickers = [ticker(record) for record in _records(fetcher, ReferenceList())]
    changes = (
        [rename(record) for record in _records(fetcher, NameChanges(FIRST_NAME_CHANGE, today))]
        if renames
        else []
    )
    if figis:
        tickers, said = fill_figis(fetcher, tickers, known, progress)
        if notes is not None:
            notes.extend(said)
    stored = [
        (row["symbol"], row["start_date"], row["end_date"], row["security_id"])
        for row in previous.iter_rows(named=True)
    ]
    asked = [change.old for change in changes]
    asked += [record.symbol for record in tickers if record.share_class_figi]
    evidence = traded(asked) if traded is not None else None
    firsts, since = listed if listed is not None else ({}, None)
    securities, attributes = build(
        tickers,
        changes,
        stored,
        evidence,
        retired_records(known, tickers),
        first_bar=firsts.get,
        since=since,
        today=today,
    )
    folded, kept, _ = when_issued.fold(
        pl.DataFrame(
            attributes, schema={k: v for k, v in ATTRIBUTES_SCHEMA.items() if k != "line"}
        ),
        pl.DataFrame(securities, schema=SECURITIES_SCHEMA),
    )
    folded = folded.select(list(ATTRIBUTES_SCHEMA))
    crossed = overlaps.involved(folded)
    folded, kept, settled = overlaps.settle(
        folded, kept, traded(crossed) if traded is not None and crossed else None
    )
    if notes is not None and any(settled.values()):
        notes.append(
            "identity: {trimmed} overlapping intervals trimmed, {dropped} left empty, "
            "{split} side-by-side lines made securities of their own".format(**settled)
        )
    kept = types.infer(kept)
    if refine is not None:
        kept, folded = refine(kept, folded)
    return ids.assign(kept, folded, previous=previous, aliases=aliases, today=today)


def first_bars(lake) -> tuple[dict[str, date], date | None]:
    """Each ticker's first stored bar, and the first day the lake has bars for."""
    from equitylake_core.lake import Lake

    firsts = (
        Lake.load(lake, "daily_bars", columns=["symbol", "trade_date"])
        .lazy()
        .group_by("symbol")
        .agg(pl.col("trade_date").min())
        .collect()
    )
    found: dict[str, date] = dict(firsts.iter_rows())
    return found, min(found.values(), default=None)


def traded_in(lake, symbols) -> Callable[[str, date, date], bool]:
    """Whether a ticker has stored bars between two days: evidence for :func:`build`.

    The bars of *symbols* (the tickers changes start from, and those with a
    share-class FIGI) are read once.
    """
    from equitylake_core.lake import Lake

    rows = (
        Lake.load(
            lake,
            "daily_bars",
            where=pl.col("symbol").is_in(sorted(set(symbols))),
            columns=["symbol", "trade_date"],
        )
        .group_by("symbol")
        .agg(pl.col("trade_date").unique().sort())
    )
    days: dict[str, list[date]] = dict(rows.iter_rows())

    def traded(symbol: str, first: date, last: date) -> bool:
        found = days.get(symbol)
        if not found:
            return False
        at = bisect_left(found, first)
        return at < len(found) and found[at] <= last

    return traded
