"""Reconcile reviewed plan terms with dated OTC actions, per original share."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from fractions import Fraction
from typing import Literal

from usequity.datasets.otc_settlements.finra import Notice, current_distributions
from usequity.datasets.otc_settlements.proof import ClassProof


@dataclass(frozen=True)
class Decision:
    """Manual finding for the specific original holding and its final class.

    The reviewer must establish finality, USD denomination, any excluded
    holders and the absence of residual claims from the underlying documents.
    The rate excludes earlier distributions and is per *then current* share.
    """

    security_id: str
    notice_id: str
    symbol: str
    document: str
    published: date
    finding: Literal["no_distribution", "final_cash", "unresolved"]
    rate: Decimal
    expired_rights: str = ""
    proof: ClassProof | None = None


def _units(event: Notice) -> Fraction:
    # A simultaneous reverse/forward transaction can cash out some holders.
    if bool(event.reverse) == bool(event.forward):
        raise ValueError("Missing or holder-dependent split terms")
    rate = event.reverse or event.forward
    if not re.fullmatch(r"[1-9]\d*:[1-9]\d*", rate):
        raise ValueError("Invalid split ratio")
    return Fraction(*map(int, rate.split(":")))


def reconcile(
    move: Notice,
    actions: Iterable[Notice],
    final: Notice,
    decision: Decision,
    notices: Iterable[Notice],
) -> float:
    """Resolve the approved path only. Never infer a payout from a deletion."""
    if (decision.notice_id, decision.symbol) != (final.reference, final.symbol):
        raise ValueError("Decision for another terminal class")
    for event in (move, final):
        if re.search(
            r"\b(?:senior (?:secured |unsecured )?notes?|sr nt|preferred|pfd|warrants?)\b",
            event.name,
            re.I,
        ):
            raise ValueError("Non-common security in an equity recovery")
    proof = decision.proof
    if proof:
        if decision.document != proof.reference:
            raise ValueError("Changed class proof")
        proof.verify(
            security_id=decision.security_id,
            notice_id=decision.notice_id,
            symbol=decision.symbol,
            finding=decision.finding,
            rate=decision.rate,
            published=decision.published,
        )
        if not move.effective or proof.effective < move.effective:
            raise ValueError("Class decision predates OTC holding")
    elif decision.document.startswith("Review "):
        raise ValueError("Missing class proof")
    rate = decision.rate
    if not rate.is_finite() or rate < 0:
        raise ValueError("Invalid final rate")
    if decision.finding == "no_distribution":
        if rate:
            raise ValueError("Nonzero final rate on a cancelled class")
    elif decision.finding != "final_cash" or not rate:
        raise ValueError("Unresolved rights or missing final rate")

    comment = final.comment
    if proof and proof.treatment == "cash_with_escrow":
        # Only the reviewed escrow has closed. Keep checking for other rights.
        comment = re.sub(r"\blitigation trust interests?\b", "", comment, count=1, flags=re.I)
    elif re.search(r"\b(?:escrow|litigation trust)\b", comment, re.I):
        raise ValueError("Unresolved escrow payments")
    if re.search(r"\b(?:elect(?:s|ed|ions?)?|opt[ -]?(?:in|out))\b", final.comment, re.I) and not (
        proof and proof.election
    ):
        raise ValueError("Missing holder election review")
    if re.search(
        r"\b(?:expected|proration|partial|not final|contingent|warrants?|CVRs?|"
        r"trust (?:units?|interests?)|electing holders?|less than|fewer than|odd[ -]lots?)\b",
        comment,
        re.I,
    ):
        raise ValueError("Unresolved terminal terms")
    if re.search(r"\bapproximate(?:ly)?\b", final.comment, re.I) and not (
        proof
        and proof.treatment == "fixed_cash"
        and final.effective
        and proof.completion.published >= final.effective
    ):
        raise ValueError("Unconfirmed approximate rate")
    if not move.move or not move.effective or not final.effective:
        raise ValueError("Missing holding dates")
    events = [*actions, final]
    symbols = {e.symbol for e in [move, *events]}
    current = current_distributions(e for e in notices if e.symbol in symbols)
    # Look beyond the supplied IDs. A missed dividend or a revised rate may
    # otherwise produce plausible amounts from a perfectly linked ticker path.
    selected = {e.reference for e in events}
    expired = ""
    for event in current.values():
        day = event.effective or event.payment or event.announced.date()
        if not move.effective <= day <= final.effective or event.action == "DD":
            continue
        if event.reason == "Ex Rights" and event.reference == decision.expired_rights:
            if event.announced.date() > decision.published:
                raise ValueError("Rights decision predates notice")
            expired = event.reference
        elif event.reference not in selected:
            raise ValueError(f"Omitted or superseded distribution {event.reference}")
    if decision.expired_rights != expired:
        raise ValueError("Unmatched rights decision")
    seen = set()
    units = Fraction(1)
    proceeds = Fraction(0)
    for event in sorted(events, key=lambda e: e.effective or e.payment or e.announced.date()):
        key = event.distribution
        if key:
            if key in seen or current.get(key) != event or event.action == "DD":
                raise ValueError(f"Repeated, cancelled or superseded distribution {key}")
            seen.add(key)
        if event == final:
            if event.cash and Decimal(event.cash) != rate:
                raise ValueError("Final rate differs from the notice")
            proceeds += units * Fraction(rate)
        elif event.reverse or event.forward or "split" in event.reason.lower():
            units *= _units(event)
        elif event.reason.startswith(("Cash Dividend", "Liquidation/")):
            if not key or not event.cash or not (event.effective or event.payment):
                raise ValueError("Incomplete distribution")
            amount = Decimal(event.cash)
            if not amount.is_finite() or amount <= 0:
                raise ValueError("Invalid interim amount")
            proceeds += units * Fraction(amount)
        elif event.reason.startswith(("Symbol Change", "Name", "Charter Cancelled")):
            continue
        elif event.successor and (
            event.reason == "Financial Status Change Bankruptcy = Q"
            or (event.reason == "Other" and event.comment.strip() == "Bankruptcy Filed")
        ):
            continue
        else:
            raise ValueError(f"Unresolved OTC action {event.reference}")
    return float(proceeds)
