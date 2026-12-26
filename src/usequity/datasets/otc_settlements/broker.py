"""Public US broker settlement notices for corroboration, never an automatic ledger."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal
from html.parser import HTMLParser

import polars as pl
from equitylake_core.source import Fetcher, Policy, Request, gather

URL = "https://robinhood.com/us/en/support/articles/corporate-actions-tracker/"
_MONTHS = (
    "January February March April May June July August September October November December".split()
)
_CASH = re.compile(
    r"(?P<event>performed a cash merger|was liquidated)\. "
    r"This means that shares were removed and shareholders will receive "
    r"\$(?P<amount>\d+(?:\.\d+)?) per share in cash(?: for the liquidation)?\."
)
_CREDIT = re.compile(
    r"performed a cash merger at \$(?P<amount>\d+(?:\.\d+)?) per share on (?P<day>[^.]+)\. "
    r"This means your shares were removed and you were credited \$(?P=amount) per share "
    r"to your Robinhood account\."
)


_LIQUIDATION = re.compile(
    r"performed a liquidation at \$(?P<amount>\d+(?:\.\d+)?) per share\. "
    r"This means your shares were removed and you were credited \$(?P=amount) per share "
    r"to your Robinhood account\."
)


@dataclass(frozen=True)
class BrokerNotice:
    day: date
    symbol: str
    issuer: str
    description: str
    # None includes pending announcements, stock elections and worthless
    # declarations. None of these proves the cash owed to a common holder.
    usd: Decimal | None

    @property
    def reference(self) -> str:
        return f"Robinhood {self.symbol} {self.day}"

    def record(self) -> bytes:
        return json.dumps(asdict(self), default=str, sort_keys=True).encode()


def cash_notice(rows: list[BrokerNotice], symbol: str, day: date, rate: Decimal) -> BrokerNotice:
    """Check a reviewed rate at the broker's displayed precision, without inferring any FX."""
    matches = [r for r in rows if (r.symbol, r.day) == (symbol, day) and r.usd is not None]
    if len(matches) != 1:
        raise ValueError("Missing or ambiguous broker cash record")
    amount = matches[0].usd
    if not rate.is_finite() or rate <= 0 or rate.quantize(amount) != amount:
        raise ValueError("Cash price differs from broker record")
    return matches[0]


def _date(value: str) -> date | None:
    m = re.fullmatch(r"([A-Z][a-z]+) (\d{1,2}), (\d{4})", value)
    if m and m[1] in _MONTHS:
        return date(int(m[3]), _MONTHS.index(m[1]) + 1, int(m[2]))
    return None


class _Tracker(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.day: date | None = None
        self.tag = ""
        self.parts: list[str] = []
        self.rows: list[BrokerNotice] = []

    def handle_starttag(self, tag, attrs):
        if tag in ("p", "h2"):
            self.tag = tag
            self.parts = []

    def handle_data(self, data):
        if self.tag:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag != self.tag:
            return
        self.tag = ""
        text = " ".join("".join(self.parts).split())
        if tag == "h2":
            self.day = _date(text)
            return
        entry = re.fullmatch(r"(.+?) \(([A-Z][A-Z0-9.]{0,11}\^?)\) (.+)", text)
        if not self.day or not entry:
            return
        issuer, symbol, detail = entry.groups()
        match = (
            _CASH.fullmatch(detail) or _CREDIT.fullmatch(detail) or _LIQUIDATION.fullmatch(detail)
        )
        if match and "day" in match.groupdict() and _date(match["day"]) != self.day:
            match = None
        amount = Decimal(match["amount"]) if match else None
        self.rows.append(BrokerNotice(self.day, symbol, issuer, detail, amount or None))


def parse_tracker(body: bytes) -> list[BrokerNotice]:
    """Read dated paragraphs only. Do not mix in scripts, repeated headings or ticker history."""
    parser = _Tracker()
    parser.feed(body.decode("utf-8"))
    parser.close()
    if not parser.rows:
        raise ValueError("No dated corporate actions found")
    return list(dict.fromkeys(parser.rows))


class _Page:
    def plan(self, gaps):
        return [Request("robinhood", "otc/us-tracker", URL, archive=False)]

    def parse(self, request, body):
        return pl.DataFrame({"body": [body]})


def tracker() -> tuple[bytes, list[BrokerNotice]]:
    """One explicit, credential-free snapshot for a review. Keep it with the evidence."""
    fetcher = Fetcher({"robinhood": Policy("robinhood", min_interval=1, attempts=2)})
    batch = gather(fetcher, _Page(), pl.DataFrame())
    if batch.failed:
        raise batch.failed[0]
    body = batch.rows.item()
    return body, parse_tracker(body)


@dataclass(frozen=True)
class EscrowPayment:
    """One escrow unit per outgoing share and its subsequent full USD liquidation."""

    opening: BrokerNotice
    closing: BrokerNotice
    initial: Decimal
    final: Decimal

    @property
    def reference(self) -> str:
        return f"Robinhood escrow {self.opening.symbol} {self.opening.day} {self.closing.day}"

    def record(self) -> bytes:
        return json.dumps(asdict(self), default=str, sort_keys=True).encode()


def escrow_payment(
    rows: list[BrokerNotice], symbol: str, earliest: date, day: date, rate: Decimal
) -> EscrowPayment:
    """Replay both USD legs. A reference to future distributions alone has no cash rate."""
    child = symbol + "^"
    if not re.fullmatch(r"[A-Z][A-Z0-9.]{0,11}", symbol):
        raise ValueError("Invalid escrow parent")
    pattern = re.compile(
        r"performed a cash merger\. This means that shares were removed and shareholders "
        r"will receive \$(\d+(?:\.\d+)?) per share in cash\. Shareholders will also receive "
        rf"an Escrow CUSIP \({re.escape(child)}\), which represents the right to receive "
        r"future distributions\."
    )
    starts = [
        (r, Decimal(m[1]))
        for r in rows
        if r.symbol == symbol
        and earliest <= r.day < day
        and (m := pattern.fullmatch(r.description))
    ]
    ends = [r for r in rows if r.symbol == child and r.day >= earliest]
    if len(starts) != 1 or len(ends) != 1:
        raise ValueError("Incomplete or ambiguous escrow history")
    opening, initial = starts[0]
    closing = ends[0]
    if (
        closing.day != day
        or not closing.description.startswith(("was liquidated.", "performed a liquidation at "))
        or closing.usd is None
        or initial <= 0
        or closing.usd <= 0
        or initial + closing.usd != rate
    ):
        raise ValueError("Escrow liquidation or total differs from broker record")
    return EscrowPayment(opening, closing, initial, closing.usd)


def stock_notice(
    rows: list[BrokerNotice], symbol: str, day: date, target: str, ratio: Decimal
) -> BrokerNotice:
    """Confirm a stock leg at the broker. This does not identify a non-elector's allocation."""
    matches = [r for r in rows if (r.symbol, r.day) == (symbol, day)]
    if len(matches) != 1 or matches[0].usd is not None:
        raise ValueError("Missing or ambiguous stock record")
    match = re.fullmatch(
        r"performed a stock merger\. Shareholders will receive (\d+(?:\.\d+)?) "
        r"(?:new )?shares of ([A-Z][A-Z0-9.]*) for each (?:old )?share of "
        r"([A-Z][A-Z0-9.]*) previously held\."
        r"(?: Fractional shares will be (?:retained|rounded up to the nearest share)\.)?",
        matches[0].description,
    )
    if (
        not match
        or (match[2], match[3]) != (target, symbol)
        or not ratio.is_finite()
        or ratio <= 0
        or Decimal(match[1]) != ratio
    ):
        raise ValueError("Unconfirmed stock leg")
    return matches[0]
