"""One mandatory common-stock reorganization followed by a stock-only merger."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal

from usequity.datasets.otc_settlements.finra import Notice
from usequity.datasets.otc_settlements.proof import Citation


@dataclass(frozen=True)
class StockBridge:
    """Reviewed *per-share* rates before account rounding, never an election.

    The UPC table must identify the outgoing common class. Verify delivery
    and the closing separately in filings. In particular a new addition
    under an old ticker is not a symbol change or proof of ownership.
    """

    security_id: str
    symbol: str
    last_trade: date
    move_id: str
    cancellation_id: str
    addition_id: str
    notice_id: str
    recipient_id: str
    new_symbol: str
    plan_rate: Decimal
    merger_rate: Decimal
    uniform_common: bool
    residual_rights: bool
    unit_review: str
    terms: Citation
    delivery: Citation
    completion: Citation

    @property
    def evidence(self) -> str:
        data = json.dumps(asdict(self), default=str, sort_keys=True, separators=(",", ":"))
        return " | ".join(
            [
                f"FINRA {self.move_id}",
                f"FINRA {self.cancellation_id}",
                f"FINRA {self.addition_id}",
                self.terms.reference,
                self.delivery.reference,
                self.completion.reference,
                "Pro rata estimate " + hashlib.sha256(data.encode()).hexdigest(),
            ]
        )

    def verify(self, row: dict, refs: Mapping[str, Notice], documents: Mapping[str, bytes]) -> None:
        ids = (self.move_id, self.cancellation_id, self.addition_id, self.notice_id)
        if len(set(ids)) != 4 or not all(i in refs for i in ids):
            raise ValueError("Missing or repeated stock conversion notice")
        move, cancel, listing, final = (refs[i] for i in ids)
        if (
            row["evidence"] != self.evidence
            or row["source"] != "finra"
            or row["outcome"] != "stock_merger"
            or row["proceeds"] != 0
            or self.uniform_common is not True
            or self.residual_rights is not False
            or not self.unit_review.strip()
            or self.recipient_id == self.security_id
            or not self.recipient_id.strip()
            or not self.new_symbol.strip()
            or any(
                row[k] != getattr(self, k)
                for k in (
                    "security_id",
                    "symbol",
                    "last_trade",
                    "notice_id",
                    "recipient_id",
                    "new_symbol",
                )
            )
        ):
            raise ValueError("Unsupported or changed stock conversion")
        if (
            not move.move
            or (move.symbol, move.effective) != (row["first_symbol"], row["first_otc"])
            or (final.symbol, final.effective) != (row["otc_symbol"], row["notice_date"])
            or move.symbol != cancel.symbol
            or cancel.symbol == listing.symbol
            or listing.symbol != final.symbol
            or cancel.reason != "Bankruptcy Plan Effective Shares Cancelled/Distribution"
            or listing.reason != "Addition"
            or final.reason != "Acquisition/Merger/Amalgamation"
            or not all(e.effective for e in (move, cancel, listing, final))
            or not self.last_trade < move.effective <= cancel.effective
            or not cancel.effective < listing.effective < final.effective
            or any(
                e.successor
                or e.cash
                or e.reverse
                or e.forward
                or e.revision > row["published"]
                or e.announced.date() > row["published"]
                or not re.search(r"\bcommon stock\b", e.name, re.I)
                or re.search(r"\b(?:warrants?|rights?|preferred|notes?)\b", e.name, re.I)
                for e in (move, cancel, listing, final)
            )
        ):
            raise ValueError("Invalid common stock conversion path")
        for n in refs.values():
            day = n.effective or n.payment or n.announced.date()
            if (
                n.reference not in ids
                and {n.symbol, n.successor}.intersection((move.symbol, listing.symbol))
                and move.effective <= day <= final.effective
            ):
                raise ValueError(f"Unreviewed action {n.reference}")
        for doc, earliest, kind in (
            (self.terms, cancel.effective, r"UPC \d{2,3}-\d{2}"),
            (self.delivery, cancel.effective, r"SEC \d{10}-\d{2}-\d{6}"),
            (self.completion, final.effective, r"SEC \d{10}-\d{2}-\d{6}"),
        ):
            if (
                not re.fullmatch(kind, doc.reference)
                or not earliest <= doc.published <= row["published"]
                or not documents.get(doc.reference)
            ):
                raise ValueError("Missing or out-of-period conversion evidence")
            doc.check(documents[doc.reference])
        if len({self.terms.sha256, self.delivery.sha256, self.completion.sha256}) != 3:
            raise ValueError("Independent conversion documents required")
        for event, rate in ((cancel, self.plan_rate), (final, self.merger_rate)):
            amounts = re.findall(r"(?<![\d.])(?:\d+\.\d+|\.\d+)(?!\d)", event.comment)
            if (
                not rate.is_finite()
                or rate <= 0
                or len(amounts) != 1
                or Decimal(amounts[0]) != rate
                or re.search(
                    r"\b(?:or|elect\w*|cash|warrants?|rights?|escrow|preferred|notes?)\b",
                    event.comment,
                    re.I,
                )
            ):
                raise ValueError("Unresolved stock conversion terms")
        if row["new_shares"] != float(self.plan_rate * self.merger_rate):
            raise ValueError("Wrong cumulative exchange ratio")
