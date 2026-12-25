"""Offline, session-specific decisions to retain the last sale instead of a close print.

A decision is evidence for one unpublished answer. It never authorizes ignoring
a published close, a missing answer, or a mismatch on a different key.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import polars as pl
from equitylake_core.raw import RawArchive
from equitylake_core.raw_store import RawArchiveError
from equitylake_core.source import FetchError

from usequity.datasets.daily_bars.massive import GroupedDaily, grouped_request
from usequity.datasets.official_closes.source import LISTING_VENUES
from usequity.sources import alpaca, massive
from usequity.symbols import plain

FILE = Path("reviews") / "official_closes.json"


@dataclass(frozen=True)
class Review:
    day: str
    symbol: str
    decision: str
    reviewed_at: str
    snapshot: int
    minutes: int
    odd_lot_at: str
    last_sale_at: str
    last_sale_size: int
    last_sale_venue: str
    observation: dict

    def validate(self) -> None:
        day = date.fromisoformat(self.day)
        bar = self.observation["daily"]
        marker = self.observation["marker"]
        price = bar["last"]
        if not (
            self.decision == "keep_last_sale"
            and plain(self.symbol)
            and self.day == str(day)
            and datetime.fromisoformat(self.reviewed_at).tzinfo is not None
            and type(self.snapshot) is int
            and self.snapshot >= 0
            and type(self.minutes) is int
            and self.minutes > 0
            and type(self.last_sale_size) is int
            and self.last_sale_size > 0
            and isinstance(self.last_sale_venue, str)
            and len(self.last_sale_venue) == 1
            and datetime.fromisoformat(self.last_sale_at).date() == day
            and datetime.fromisoformat(self.last_sale_at).tzinfo is not None
            and bar["source"] == alpaca.NAME
            and bar["close_basis"] == "last_sale"
            and math.isfinite(price)
            and price > 0
            and bar["close"] == price == self.observation["reference"]
            and self.observation["published"] is False
            and marker["basis"] == "official_close"
            and marker["venue"] in LISTING_VENUES[self.observation["listing"]]
            and math.isfinite(marker["price"])
            and marker["price"] > 0
            and marker["price"] != price
            and self.observation["prints"]
            and all(
                "M" in tick["c"] and not {"6", "9"}.intersection(tick["c"])
                for tick in self.observation["prints"]
            )
            and datetime.fromisoformat(marker["at"]).date() == day
            and datetime.fromisoformat(marker["at"]).tzinfo is not None
            and datetime.fromisoformat(self.odd_lot_at).date() == day
            and datetime.fromisoformat(self.odd_lot_at) < datetime.fromisoformat(marker["at"])
        ):
            raise ValueError("invalid last-sale review")
        self.print_record()

    def print_record(self) -> dict:
        marker = self.observation["marker"]
        for trade in self.observation["prints"]:
            if (
                trade["x"] == marker["venue"]
                and trade["p"] == marker["price"]
                and math.isfinite(trade["s"])
                and trade["s"] > 0
                and "M" in trade["c"]
                and datetime.fromisoformat(trade["t"]) == datetime.fromisoformat(marker["at"])
            ):
                return trade
        raise ValueError("reviewed marker absent from the tape")

    def result(self, current: dict) -> dict:
        changed = [key for key, value in current.items() if self.observation.get(key) != value]
        marker = self.print_record()
        return {
            "date": self.day,
            "symbol": self.symbol,
            "decision": self.decision,
            "state": "changed" if changed else "verified",
            "changed": changed,
            "snapshot": self.snapshot,
            "reviewed_at": self.reviewed_at,
            "last": self.observation["daily"]["last"],
            "reference": self.observation["reference"],
            "minutes": self.minutes,
            "listing": self.observation["listing"],
            "venue": marker["x"],
            "marker": marker["p"],
            "quantity": marker["s"],
            "marker_at": marker["t"],
            "odd_lot_at": self.odd_lot_at,
            "last_sale_at": self.last_sale_at,
            "last_sale_size": self.last_sale_size,
            "last_sale_venue": self.last_sale_venue,
            "current_close": (current["daily"] or {}).get("close"),
            "current_marker": (current["marker"] or {}).get("price"),
        }


def load(root: Path) -> dict[date, dict[str, Review]]:
    """Read the explicit decisions, never learn them from the latest replay."""
    try:
        body = json.loads((root / FILE).read_bytes())
    except FileNotFoundError:
        return {}
    if body["format"] != 1 or not isinstance(body["reviews"], list):
        raise ValueError("unknown close review format")
    result: dict[date, dict[str, Review]] = {}
    for item in body["reviews"]:
        review = Review(**item)
        review.validate()
        by_symbol = result.setdefault(date.fromisoformat(review.day), {})
        if review.symbol in by_symbol:
            raise ValueError("duplicate close review")
        by_symbol[review.symbol] = review
    return result


def references(archive: RawArchive, day: date) -> dict[str, float]:
    request = grouped_request(day)
    try:
        body = archive.latest(massive.NAME, request.key)
        if body is not None:
            rows = GroupedDaily().parse(request, body)
            return dict(rows.select("symbol", "close").iter_rows())
    except (OSError, RawArchiveError, FetchError):
        pass
    return {}


def observe(
    daily: pl.DataFrame,
    selected: pl.DataFrame,
    published: bool,
    mic: str | None,
    reference: float | None,
    prints: list[dict],
) -> dict:
    """Compare semantic values only, independent of page order and capture timestamps."""
    bar = daily.drop("trade_date", "symbol").row(0, named=True) if daily.height == 1 else None
    marker = None
    if selected.height == 1:
        marker = selected.drop("trade_date", "symbol").row(0, named=True)
        marker["at"] = marker["at"].isoformat()
    unique = {json.dumps(item, sort_keys=True): item for item in prints}
    return {
        "daily": bar,
        "marker": marker,
        "listing": mic,
        "reference": reference,
        "prints": [unique[key] for key in sorted(unique)],
        "published": published,
    }
