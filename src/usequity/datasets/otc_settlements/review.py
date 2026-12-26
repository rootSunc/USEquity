"""Cross-check an explicitly reviewed ledger against the local FINRA originals."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping

import polars as pl

from usequity.datasets.otc_settlements import broker
from usequity.datasets.otc_settlements.bridge import StockBridge
from usequity.datasets.otc_settlements.finra import Notice, latest, redemption
from usequity.datasets.otc_settlements.proceeds import Decision, reconcile
from usequity.datasets.otc_settlements.spec import SPEC
from usequity.datasets.otc_settlements.warrants import WarrantPackage

_REASONS = {
    "cash_merger": "Acquisition/Merger/Amalgamation",
    "stock_merger": "Acquisition/Merger/Amalgamation",
    "liquidation": "Liquidation/Final Distribution",
    "no_recovery": "Bankruptcy Plan Effective/Shares Cancelled",
}


def validate_review(
    frame: pl.DataFrame,
    notices: Iterable[Notice],
    *,
    decisions: Iterable[Decision | StockBridge | WarrantPackage] | None = None,
    documents: Mapping[str, bytes] | None = None,
) -> None:
    """Check links in a reviewed import. The caller must establish the economics.

    Evidence references are separated by a vertical bar. The first FINRA
    reference is the market move. Include the symbol changes, interim cash
    notices and the SEC accession for a reviewed plan. Keep the final notice
    ID in its own column. Supply the original class decisions for cash and
    plan reconciliation. Without them this only checks legacy source links.
    Supply the archived terms and confirmation by citation reference for
    each Review digest. Never infer zero merely from a Q suffix or deletion.
    """
    tracker = None
    findings = {}
    for item in decisions or ():
        if item.notice_id in findings:
            raise ValueError("Duplicate OTC decision")
        findings[item.notice_id] = item
    refs = {r.reference: r for r in latest(notices)}
    if (
        frame.unique(list(SPEC.key)).height != frame.height
        or frame["notice_id"].n_unique() != frame.height
    ):
        raise ValueError("Duplicate OTC holding or terminal notice")
    for row in frame.select(list(SPEC.columns)).iter_rows(named=True):
        evidence = row["evidence"].split(" | ")
        ids = [part[6:] for part in evidence if part.startswith("FINRA ")]
        if not ids or not all(i in refs for i in [*ids, row["notice_id"]]):
            raise ValueError(f"Missing OTC evidence for {row['symbol']}")
        move, final = refs[ids[0]], refs[row["notice_id"]]
        if not move.move or (move.symbol, move.effective) != (
            row["first_symbol"],
            row["first_otc"],
        ):
            raise ValueError(f"Wrong market transfer for {row['symbol']}")
        finding = findings.pop(final.reference, None)
        if isinstance(finding, WarrantPackage):
            finding.verify(row, refs, documents or {})
            for doc in finding.supporting:
                if doc.reference.startswith("Broker "):
                    if doc.reference != f"Broker {final.symbol}" or documents is None:
                        raise ValueError("Different broker ticker")
                    finding.check_broker(
                        broker.parse_tracker(documents[doc.reference]), final.symbol, doc.published
                    )
            continue
        if row["outcome"] == "property_estimate" or any(
            part.startswith("Property estimate") for part in evidence
        ):
            raise ValueError("Missing warrant package review")
        if isinstance(finding, StockBridge):
            finding.verify(row, refs, documents or {})
            continue
        if any(part.startswith("Pro rata estimate") for part in evidence):
            raise ValueError("Missing stock conversion review")
        if row["outcome"] == "stock_merger" and (
            finding
            or re.search(
                r"\b(?:or|elect\w*|prorat\w*|escrow|warrants?|CVRs?)\b", final.comment, re.I
            )
            or any(refs[i].reverse and refs[i].forward for i in ids[1:])
        ):
            raise ValueError("Unresolved stock allocation")
        if not finding and (
            decisions is not None or any(part.startswith("UPC ") for part in evidence)
        ):
            raise ValueError("Missing OTC decision")
        proof = finding.proof if finding else None
        reviews = [part for part in evidence if part.startswith("Review ")]
        if reviews != ([proof.reference] if proof else []):
            raise ValueError("Missing or unrelated class proof")
        default = proof is not None and proof.election is not None
        if evidence.count("Holder non-electing") != int(default):
            raise ValueError("Missing or unrelated holder assumption")
        broker_cash = False
        if proof:
            for doc in proof.citations:
                if doc.reference not in [*evidence, f"FINRA {final.reference}"]:
                    raise ValueError("Missing distribution evidence")
                if not documents or doc.reference not in documents:
                    raise ValueError("Missing archived distribution evidence")
                doc.check(documents[doc.reference])
                if doc.reference.startswith("Robinhood "):
                    if broker.URL not in documents:
                        raise ValueError("Missing archived broker tracker")
                    if tracker is None:
                        tracker = broker.parse_tracker(documents[broker.URL])
                    if doc.published < row["first_otc"]:
                        raise ValueError("Broker record predates holding")
                    if doc.reference.startswith("Robinhood escrow "):
                        if row["outcome"] != "cash_merger" or not final.effective:
                            raise ValueError("Expected escrow on a dated cash merger")
                        record = broker.escrow_payment(
                            tracker, final.symbol, final.effective, doc.published, finding.rate
                        )
                    else:
                        record = broker.cash_notice(
                            tracker, final.symbol, doc.published, finding.rate
                        )
                    if record.reference != doc.reference:
                        raise ValueError("Wrong broker citation")
                    doc.check(record.record())
                    broker_cash = True
        if default and proof.treatment == "fixed_cash" and not broker_cash:
            raise ValueError("Missing non-electing cash confirmation")
        if finding:
            if (
                finding.security_id != row["security_id"]
                or finding.document not in [*evidence, f"FINRA {final.reference}"]
                or finding.published > row["published"]
                or finding.finding == "unresolved"
                or (row["outcome"] == "no_recovery" and finding.finding != "no_distribution")
                or (
                    finding.finding == "no_distribution"
                    and row["outcome"] != ("liquidation" if row["proceeds"] > 0 else "no_recovery")
                )
            ):
                raise ValueError("Decision does not support this holding")
        if len(set(ids)) != len(ids) or final.reference in ids:
            raise ValueError("Duplicate OTC notice")
        reason = _REASONS[row["outcome"]]
        if finding and row["outcome"] == "liquidation" and row["proceeds"] > 0:
            # A plan can cancel the residual for zero after an earlier dividend.
            if finding.finding == "no_distribution":
                reason = _REASONS["no_recovery"]
            elif final.reason == "Bankruptcy Plan Effective Shares Cancelled/Distribution":
                reason = final.reason
        if proof and proof.treatment == "fixed_cash" and row["outcome"] == "liquidation":
            if redemption(final) or final.reason == _REASONS["no_recovery"]:
                if not broker_cash:
                    raise ValueError("Class-specific cash confirmation required")
                reason = final.reason
        if final.reason == "Company Going Private":
            if (
                not proof
                or proof.treatment != "fixed_cash"
                or row["outcome"] != "cash_merger"
                or final.action != "SD"
                or re.search(
                    r"split|fractional|fewer than|odd[ -]lot|threshold", final.comment, re.I
                )
            ):
                raise ValueError("Unresolved going-private terms")
            reason = final.reason
        if proof and proof.treatment == "vesting_without_consideration":
            # Asset purchases can end quoting years before a monitor certifies
            # that old common shares were extinguished without consideration.
            if not final.effective or proof.effective < final.effective or final.cash:
                raise ValueError("Conflicting vesting terms")
            reason = _REASONS["cash_merger"]
        if (final.symbol, final.effective, final.reason) != (
            row["otc_symbol"],
            row["notice_date"],
            reason,
        ):
            raise ValueError(f"Wrong terminal notice for {row['symbol']}")
        actions = [refs[i] for i in ids[1:]]
        chain = move.symbol
        for event in sorted(actions, key=lambda n: n.effective or n.payment or n.announced.date()):
            day = event.effective or event.payment or event.announced.date()
            if finding and not row["first_otc"] <= day <= row["notice_date"]:
                raise ValueError("Action outside OTC holding period")
            if event.successor and event.symbol != event.successor:
                if (
                    event.symbol != chain
                    or not event.effective
                    or not row["first_otc"] <= event.effective <= row["notice_date"]
                ):
                    raise ValueError(f"Unrelated symbol change for {row['symbol']}")
                chain = event.successor
            elif event.symbol != chain:
                raise ValueError(f"Unrelated distribution for {row['symbol']}")
        if chain != final.symbol:
            raise ValueError(f"Missing symbol change for {row['symbol']}")
        if row["published"] < row["notice_date"] or any(
            refs[i].announced.date() > row["published"] for i in [*ids, final.reference]
        ):
            raise ValueError("OTC evidence postdates publication")
        if finding:
            amount = reconcile(move, actions, final, finding, refs.values())
            if row["proceeds"] != amount:
                raise ValueError("Proceeds do not match the reviewed components")
        if row["outcome"] == "no_recovery" or (finding and finding.finding == "no_distribution"):
            plan = any(re.fullmatch(r"SEC \d{10}-\d{2}-\d{6}", part) for part in evidence)
            if finding:
                plan = (
                    re.fullmatch(r"SEC \d{10}-\d{2}-\d{6}|UPC \d{2,3}-\d{2}", finding.document)
                    is not None
                )
            explicit = re.search(
                "no distributions will be made on account of any equity interest",
                final.comment,
                re.I,
            )
            if not (plan or explicit or proof) or re.search(
                r"warrants?|contingent|trust interests?", final.comment, re.I
            ):
                raise ValueError(f"Unresolved rights for {row['symbol']}")
    if findings:
        raise ValueError("Unused OTC decision")
