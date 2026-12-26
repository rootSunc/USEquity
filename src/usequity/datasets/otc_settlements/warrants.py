"""Issuer fair value of a mandatory distribution at bankruptcy emergence."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from usequity.datasets.otc_settlements.broker import BrokerNotice
from usequity.datasets.otc_settlements.finra import Notice, holding_path
from usequity.datasets.otc_settlements.proof import Citation


@dataclass(frozen=True)
class Delivery:
    """Units delivered per predecessor share, before account-level rounding."""

    instrument: str
    kind: Literal["stock", "warrant"]
    rate: Decimal


@dataclass(frozen=True)
class FairValue:
    """One issuer valuation. Its denominator must match its numerator.

    For a single series, use the value of the series and count outstanding
    (or a quoted unit value over one). For an inseparable package, use only
    the allocation to old common and divide by the old common count.
    """

    instruments: tuple[str, ...]
    usd: Decimal
    units: int
    basis: Literal["issued", "old_common"] = "issued"


@dataclass(frozen=True)
class WarrantPackage:
    security_id: str
    symbol: str
    last_trade: date
    path: tuple[str, ...]
    effective: date
    deliveries: tuple[Delivery, ...]
    valuations: tuple[FairValue, ...]
    uniform_common: bool
    residual_rights: bool
    reconciliation: str
    issuance: Citation
    valuation: Citation
    supporting: tuple[Citation, ...]

    @property
    def notice_id(self) -> str:
        return self.path[-1]

    @property
    def evidence(self) -> str:
        data = json.dumps(asdict(self), default=str, sort_keys=True, separators=(",", ":"))
        return " | ".join(
            [
                *(f"FINRA {i}" for i in self.path[:-1]),
                *(d.reference for d in (self.issuance, self.valuation, *self.supporting)),
                "Property estimate " + hashlib.sha256(data.encode()).hexdigest(),
            ]
        )

    def value(self) -> Decimal:
        """Price the entire bundle once. No sale, exercise or later dividend is assumed."""
        if (
            self.uniform_common is not True
            or self.residual_rights is not False
            or not self.reconciliation.strip()
        ):
            raise ValueError("Unresolved class or remaining rights")
        rates = {}
        for delivery in self.deliveries:
            name = delivery.instrument.strip().casefold()
            if (
                not name
                or name in rates
                or delivery.kind not in ("stock", "warrant")
                or not delivery.rate.is_finite()
                or delivery.rate <= 0
            ):
                raise ValueError("Invalid or repeated delivery")
            rates[name] = delivery.rate
        if not any(d.kind == "warrant" for d in self.deliveries):
            raise ValueError("Missing warrant")
        total = Decimal(0)
        for mark in self.valuations:
            if (
                not mark.usd.is_finite()
                or mark.usd <= 0
                or type(mark.units) is not int
                or mark.units <= 0
                or not mark.instruments
                or mark.basis not in ("issued", "old_common")
                or (mark.basis == "issued" and len(mark.instruments) != 1)
            ):
                raise ValueError("Invalid or mixed valuation pool")
            multiple = Decimal(1)
            for instrument in mark.instruments:
                rate = rates.pop(instrument.strip().casefold(), None)
                if rate is None:
                    raise ValueError("Unknown or repeated valuation")
                if mark.basis == "issued":
                    multiple = rate
            total += multiple * mark.usd / mark.units
        if rates:
            raise ValueError("Unpriced delivery")
        return total

    def verify(self, row: dict, refs: Mapping[str, Notice], documents: Mapping[str, bytes]) -> None:
        if (
            len(set(self.path)) != len(self.path)
            or len(self.path) < 2
            or not all(i in refs for i in self.path)
        ):
            raise ValueError("Incomplete warrant notice path")
        move, *changes, final = [refs[i] for i in self.path]
        if (
            row["source"] != "finra"
            or row["outcome"] != "property_estimate"
            or any(
                row[k] != getattr(self, k)
                for k in ("security_id", "symbol", "last_trade", "notice_id", "evidence")
            )
            or any(row[k] is not None for k in ("new_symbol", "recipient_id", "new_shares"))
            or row["proceeds"] != float(self.value())
        ):
            raise ValueError("Changed warrant distribution")
        if (
            not move.effective
            or not final.effective
            or (row["otc_symbol"], row["notice_date"]) != (final.symbol, final.effective)
            or not move.effective <= self.effective <= final.effective
            or self.last_trade > self.effective
            or (self.last_trade == final.effective and move.effective >= self.last_trade)
            or holding_path(move, refs.values()) != [*changes, final]
            or final.successor
            or final.action != "SD"
            or final.reason
            not in (
                "Bankruptcy Plan Effective/Shares Cancelled",
                "Bankruptcy Plan Effective Shares Cancelled/Distribution",
            )
            or any(c.action != "SC" or not c.successor for c in changes)
            or re.search(
                r"\b(?:elect\w*|preferred|subscription|escrow|opt[- ]out)\b", final.comment, re.I
            )
        ):
            raise ValueError("Unsupported warrant notice path")
        # Check explicit per-share rates in a Daily List cancellation. The
        # absence of a rate never authorizes inferring one from a cancellation.
        amounts = re.findall(r"(?<![\d.])0\.\d+", final.comment)
        if any(Decimal(rate) not in {d.rate for d in self.deliveries} for rate in amounts):
            raise ValueError("Conflicting FINRA delivery rate")
        symbols = {refs[i].symbol for i in self.path}
        for event in refs.values():
            day = event.effective or event.payment or event.announced.date()
            if event.symbol not in symbols or not move.effective <= day <= final.effective:
                continue
            if (
                event.cash not in ("", "0")
                or event.reverse
                or event.forward
                or event.distribution
                or (
                    event.reference in self.path
                    and (
                        max(event.announced.date(), event.revision, day) > row["published"]
                        or re.search(
                            r"\b(?:preferred|warrants?|rights?|notes?)\b", event.name, re.I
                        )
                    )
                )
            ):
                raise ValueError("Conflicting action or publication date")
        docs = (self.issuance, self.valuation, *self.supporting)
        if (
            not self.supporting
            or len({d.reference for d in docs}) != len(docs)
            or len({d.sha256 for d in docs}) != len(docs)
            or any(
                not re.fullmatch(r"SEC \d{10}-\d{2}-\d{6}", d.reference)
                or d.published < self.effective
                for d in (self.issuance, self.valuation)
            )
        ):
            raise ValueError("Missing independent issuance or valuation evidence")
        for d in docs:
            if (
                not d.reference.strip()
                or "|" in d.reference
                or d.reference.startswith("FINRA ")
                or d.published > row["published"]
                or d.reference not in documents
            ):
                raise ValueError("Missing or premature warrant evidence")
            d.check(documents[d.reference])

    def check_broker(self, notices: list[BrokerNotice], symbol: str, published: date) -> None:
        """Reconcile all legs, including separate postings under one old ticker."""
        expected = sorted((d.kind, d.rate) for d in self.deliveries)
        found = []
        for n in notices:
            if n.symbol != symbol or not self.effective <= n.day <= published:
                continue
            if n.usd is not None or not n.description.startswith(
                ("performed a stock merger.", "performed a reorganization", "distributed warrants.")
            ):
                raise ValueError("Unexpected broker record")
            if re.search(r"\b(?:cash|escrow|election|rights?|or)\b", n.description, re.I):
                raise ValueError("Conditional broker distribution")
            matches = re.findall(
                r"\b(\d+(?:\.\d+)?) (?:new |Series [A-Z] |[A-Z]{2,6} )?(share|warrant)s?\b",
                n.description,
            )
            if not matches or len(matches) != len(re.findall(r"\d+\.\d+", n.description)):
                raise ValueError("Incomplete broker terms")
            for rate, kind in matches:
                found.append(("stock" if kind == "share" else kind, Decimal(rate)))
            for issuer in re.findall(r"for each (\w+) share", n.description):
                if issuer != symbol:
                    raise ValueError("Different predecessor")
            for target in re.findall(r"shares of ([A-Z][A-Z0-9.]*)", n.description):
                if not any(d.kind == "stock" and d.instrument == target for d in self.deliveries):
                    raise ValueError("Different stock recipient")
        if sorted(found) != expected:
            raise ValueError("Missing or conflicting broker deliveries")
