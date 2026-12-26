"""Holder-specific entitlements. Only a position-independent default can enter returns."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

Basis = Literal["registered", "participant", "plan_holder"]


@dataclass(frozen=True)
class CashOut:
    """One size-dependent branch only. The caller verifies the plan's aggregation rules."""

    basis: Basis
    last_eligible_share_count: int
    usd_per_share: Decimal | None

    def applies(self, basis: Basis, shares: int) -> bool:
        if basis != self.basis or basis not in ("registered", "participant", "plan_holder"):
            raise ValueError("Wrong holding basis")
        limit = self.last_eligible_share_count
        if type(shares) is not int or type(limit) is not int or min(shares, limit) < 1:
            raise ValueError("Positive whole share counts required")
        return shares <= limit

    def cash(self, basis: Basis, shares: int) -> Decimal:
        if not self.applies(basis, shares):
            raise ValueError("Other branch applies")
        rate = self.usd_per_share
        if rate is None or not rate.is_finite() or rate <= 0:
            raise ValueError("Unconfirmed cash rate")
        return shares * rate


@dataclass(frozen=True)
class Election:
    """A reviewed choice of a different distribution, separate from ordinary paperwork.

    A passive holder submits no voluntary election. The default must be the same
    for every position size and registration route. Verify this against the plan.
    """

    mechanism: Literal["opt_in", "opt_out", "prorated", "documentation"]
    condition: str
    alternative: str
    uniform_default: bool
    transferable_choice: bool

    def check_default(self) -> None:
        if (
            self.mechanism != "opt_in"
            or self.uniform_default is not True
            or self.transferable_choice is not False
            or not self.condition.strip()
            or not self.alternative.strip()
        ):
            raise ValueError("Unresolved holder eligibility or election")
