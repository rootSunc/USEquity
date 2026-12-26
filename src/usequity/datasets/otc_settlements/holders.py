"""Holder-specific entitlements. Only a position-independent default can enter returns."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_DOWN, ROUND_HALF_UP, ROUND_UP, Decimal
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


def whole_units(shares: int, rate: Decimal, rounding: Literal["down", "up", "nearest"]) -> int:
    """Apply one distribution's rule to the entire eligible position before the next leg."""
    modes = {"down": ROUND_DOWN, "up": ROUND_UP, "nearest": ROUND_HALF_UP}
    if type(shares) is not int or shares < 1 or not rate.is_finite() or rate <= 0:
        raise ValueError("Invalid position or distribution rate")
    if rounding not in modes:
        raise ValueError("Unknown fractional treatment")
    return int((rate * shares).to_integral_value(rounding=modes[rounding]))


@dataclass(frozen=True)
class Allocation:
    """Agent-confirmed numbers of old shares assigned to each leg for one holder.

    Both counts are needed, including a confirmed zero. No issuer-wide
    allocation percentage, election request or accounting total can fill them.
    """

    held: int
    cash_shares: int | None
    stock_shares: int | None

    def proceeds(
        self, cash_rate: Decimal, exchange_ratio: Decimal, *, interim: Decimal = Decimal(0)
    ) -> tuple[Decimal, Decimal]:
        """Gross USD and stock units before the agent settles fractions, never a quote."""
        counts = (self.held, self.cash_shares, self.stock_shares)
        if any(type(n) is not int or n < 0 for n in counts) or self.held == 0:
            raise ValueError("Missing or invalid final allocation")
        if self.cash_shares + self.stock_shares != self.held:
            raise ValueError("Allocation does not exhaust holding")
        if (
            not all(n.is_finite() for n in (cash_rate, exchange_ratio, interim))
            or min(cash_rate, exchange_ratio) <= 0
            or interim < 0
        ):
            raise ValueError("Invalid exchange terms")
        return (
            cash_rate * self.cash_shares + interim * self.held,
            exchange_ratio * self.stock_shares,
        )
