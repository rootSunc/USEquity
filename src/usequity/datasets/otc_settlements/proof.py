"""Bind a human review of class terms and completion to one terminal holding."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from usequity.datasets.otc_settlements.holders import Election


@dataclass(frozen=True)
class Citation:
    """One archived exhibit, or a separately labelled manual reading of a public notice."""

    reference: str
    published: date
    sha256: str

    def check(self, body: bytes) -> None:
        if hashlib.sha256(body).hexdigest() != self.sha256:
            raise ValueError(f"Changed evidence for {self.reference}")


@dataclass(frozen=True)
class ClassProof:
    """The reviewer checks the final version, original class and any surviving rights.

    Terms give the entitlement. Completion verifies that these terms took effect.
    A later vesting order may dispose of shares long after a trading deletion.
    A case number or URL alone never establishes the economics.
    """

    security_id: str
    notice_id: str
    symbol: str
    case: str
    share_class: str
    beneficiary: Literal["original_common", "creditor", "other"]
    terms: Citation
    completion: Citation
    effective: date
    treatment: Literal[
        "no_distribution", "vesting_without_consideration", "fixed_cash", "cash_with_escrow", "open"
    ]
    usd_per_share: Decimal | None
    residual_rights: bool
    election: Election | None = None
    confirmation: Citation | None = None

    @property
    def citations(self) -> tuple[Citation, ...]:
        required = (self.terms, self.completion)
        return (*required, self.confirmation) if self.confirmation else required

    @property
    def reference(self) -> str:
        # Keep the digest of earlier two-document reviews stable.
        payload = {
            key: value
            for key, value in asdict(self).items()
            if value is not None or key not in ("election", "confirmation")
        }
        data = json.dumps(payload, default=str, sort_keys=True, separators=(",", ":"))
        return "Review " + hashlib.sha256(data.encode()).hexdigest()

    @property
    def available(self) -> date:
        return max(self.effective, *(doc.published for doc in self.citations))

    def verify(
        self,
        *,
        security_id: str,
        notice_id: str,
        symbol: str,
        finding: str,
        rate: Decimal,
        published: date,
    ) -> None:
        if (security_id, notice_id, symbol) != (self.security_id, self.notice_id, self.symbol):
            raise ValueError("Class proof for another holding")
        if (
            not self.case.strip()
            or not self.share_class.strip()
            or self.beneficiary != "original_common"
        ):
            raise ValueError("Missing case or original class")
        if self.election is not None:
            self.election.check_default()
            if self.treatment not in ("fixed_cash", "no_distribution") or not re.fullmatch(
                r"SEC \d{10}-\d{2}-\d{6}", self.terms.reference
            ):
                raise ValueError("Governing election terms required")
            if self.treatment == "fixed_cash" and not self.confirmation:
                raise ValueError("Missing confirmation of default cash")
        if self.confirmation and self.confirmation.published < self.effective:
            raise ValueError("Premature confirmation")
        for doc in self.citations:
            if (
                not doc.reference.strip()
                or "|" in doc.reference
                or not re.fullmatch("[0-9a-f]{64}", doc.sha256)
            ):
                raise ValueError("Invalid evidence reference")
        if len({doc.reference for doc in self.citations}) != len(self.citations) or len(
            {doc.sha256 for doc in self.citations}
        ) != len(self.citations):
            raise ValueError("Independent completion evidence required")
        if (
            self.completion.published < max(self.effective, self.terms.published)
            or published < self.available
        ):
            raise ValueError("Premature distribution decision")
        if self.residual_rights is not False or self.treatment not in (
            "no_distribution",
            "vesting_without_consideration",
            "fixed_cash",
            "cash_with_escrow",
        ):
            raise ValueError("Unresolved distribution rights")
        if (
            self.usd_per_share is None
            or not self.usd_per_share.is_finite()
            or self.usd_per_share != rate
        ):
            raise ValueError("Unsupported USD amount")
        escrow = self.confirmation and self.confirmation.reference.startswith("Robinhood escrow ")
        if self.treatment == "cash_with_escrow":
            if not escrow or self.confirmation.published < self.completion.published:
                raise ValueError("Missing or premature escrow liquidation")
        elif escrow:
            raise ValueError("Unexpected escrow confirmation")
        if self.treatment in ("fixed_cash", "cash_with_escrow"):
            if finding != "final_cash" or rate <= 0:
                raise ValueError("Missing final cash entitlement")
        elif finding != "no_distribution" or rate:
            raise ValueError("Expected explicit zero recovery")
