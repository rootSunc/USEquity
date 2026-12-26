"""Reconstruct the listing venues known for a session from retained reference answers."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date

import polars as pl
from equitylake_core.raw import RawArchive
from equitylake_core.raw_store import RawArchiveError
from equitylake_core.source import Request

from usequity.datasets.official_closes import listing_on
from usequity.datasets.securities.vendors.massive import (
    listing_mic,
    listing_request,
    listings_request,
    parse_listing,
    tickers_request,
)
from usequity.sources import massive


def _matches(entry: dict, request: Request) -> bool:
    return (
        entry.get("response_status") == 200
        and entry.get("request_key") == request.key
        and entry.get("url") == request.url
        and entry.get("request_params") == dict(request.params)
    )


def _directory(archive: RawArchive, request: Request, entries: list[dict]) -> dict[str, dict]:
    """Accept only a complete directory. Follow the vendor's exact pagination links."""
    rows: dict[str, dict] = {}
    while True:
        candidates = [e for e in entries if _matches(e, request)]
        if not candidates:
            return {}
        entry = max(candidates, key=lambda e: e["captured_at"])
        try:
            body = archive.body(massive.NAME, entry)
            page = json.loads(body)
            if not isinstance(page, dict) or page.get("status") != "OK":
                return {}
            batch = page.get("results")
            if not isinstance(batch, list) or not batch or page.get("count") != len(batch):
                return {}
            for row in batch:
                symbol = row.get("ticker") if isinstance(row, dict) else None
                if not isinstance(symbol, str) or not symbol or symbol in rows:
                    return {}
                if (
                    row.get("market") != "stocks"
                    or row.get("locale") != "us"
                    or row.get("active") is not True
                ):
                    return {}
                rows[symbol] = row
            following = massive.next_page(request, body)
        except (OSError, RawArchiveError, ValueError, TypeError):
            return {}
        if following is None:
            return rows
        request = following


def _previous(archive: RawArchive, day: date) -> dict[str, dict]:
    """The latest active directory captured by this date, never a later refresh."""
    first = tickers_request(True)
    pages = [
        e
        for _, e in archive.store.sidecars("tickers", massive.NAME)
        if e["captured_at"][:10] <= str(day)
        and (e.get("request_key") or "").split("#")[0] == first.key
    ]
    latest = max((e["captured_at"] for e in pages if _matches(e, first)), default=None)
    if latest is None:
        return {}
    return _directory(archive, first, [e for e in pages if e["captured_at"] >= latest])


def _singles(archive: RawArchive, day: date, history: pl.DataFrame) -> dict[str, set[str]]:
    # A ticker can vanish from the active list on its final trading day.
    terminal = dict(
        history.filter(pl.col("end_date") == day).select("symbol", "security_id").iter_rows()
    )
    evidence = defaultdict(set)
    for kind in ("listing", "delisted"):
        active = kind == "listing"
        for _, entry in archive.store.sidecars(kind, massive.NAME):
            params = entry.get("request_params")
            if not isinstance(params, dict) or params.get("date") != str(day):
                continue
            symbol = params.get("ticker")
            if not isinstance(symbol, str) or not symbol:
                continue
            if not active and symbol not in terminal:
                continue
            if not _matches(entry, listing_request(day, symbol, active=active)):
                continue
            try:
                mic = parse_listing(
                    archive.body(massive.NAME, entry),
                    symbol,
                    terminal=None if active else (day, terminal[symbol]),
                )
            except (OSError, RawArchiveError, ValueError):
                continue
            if mic:
                evidence[symbol].add(mic)
    return evidence


def replay_listing(
    archive: RawArchive, history: pl.DataFrame, securities: pl.DataFrame, day: date
) -> dict[str, str | None]:
    """Dated answers take precedence. A ticker alone cannot carry a venue across dates."""
    request = listings_request(day)
    pages = [
        e
        for _, e in archive.store.sidecars("listings", massive.NAME)
        if (e.get("request_key") or "").split("#")[0] == request.key
    ]
    dated = _directory(archive, request, pages)
    previous = _previous(archive, day)
    if dated:
        listing = {symbol: listing_mic(row) for symbol, row in dated.items()}
        for symbol, row in dated.items():
            if listing[symbol] or symbol not in previous:
                continue
            older = previous[symbol]
            ids = ("share_class_figi", "composite_figi")
            if all(row.get(key) and row[key] == older.get(key) for key in ids):
                listing[symbol] = listing_mic(older)
    else:
        listing = listing_on(history, securities, day)
        held = history.filter(
            (pl.col("start_date").is_null() | (pl.col("start_date") <= day))
            & (pl.col("end_date").is_null() | (pl.col("end_date") >= day))
        )
        for symbol, identity in held.select("symbol", "security_id").iter_rows():
            older = previous.get(symbol)
            if older and identity and identity == older.get("share_class_figi"):
                listing[symbol] = listing_mic(older)
    for symbol, choices in _singles(archive, day, history).items():
        if symbol in dated and (mic := listing_mic(dated[symbol])):
            choices.add(mic)
        # Contradictory session evidence cannot establish a primary venue.
        listing[symbol] = next(iter(choices)) if len(choices) == 1 else None
    return listing


def dated_classes(archive: RawArchive) -> dict[str, list[tuple[date, dict]]]:
    """Identity evidence from complete dated directories, in trading date order."""
    pages = defaultdict(list)
    for _, entry in archive.store.sidecars("listings", massive.NAME):
        key = entry.get("request_key", "").partition("#")[0]
        if not key.startswith("listings/"):
            continue
        try:
            day = date.fromisoformat(key.removeprefix("listings/"))
        except ValueError:
            continue
        pages[day].append(entry)
    records = defaultdict(list)
    for day in sorted(pages):
        for ticker, record in _directory(archive, listings_request(day), pages[day]).items():
            records[ticker].append((day, record))
    for _, entry in archive.store.sidecars("listing", massive.NAME):
        params = entry.get("request_params") or {}
        symbol = params.get("ticker")
        if not symbol:
            continue
        try:
            day = date.fromisoformat(params["date"])
            if not _matches(entry, listing_request(day, symbol)):
                continue
            body = archive.body(massive.NAME, entry)
            if parse_listing(body, symbol):
                records[symbol].append((day, json.loads(body)["results"][0]))
        except (OSError, RawArchiveError, ValueError, KeyError, TypeError):
            continue
    return {s: sorted(xs, key=lambda item: item[0]) for s, xs in records.items()}
