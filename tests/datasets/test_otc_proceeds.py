"""Revisions, split units and class-level findings on a synthetic holding."""

import hashlib
import json
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

import polars as pl
import pytest

from usequity.datasets.otc_settlements import broker, finra
from usequity.datasets.otc_settlements.holders import CashOut, Election
from usequity.datasets.otc_settlements.proceeds import Decision, reconcile
from usequity.datasets.otc_settlements.proof import Citation, ClassProof
from usequity.datasets.otc_settlements.review import validate_review

MOVE = finra.Notice(
    "100",
    datetime(2021, 1, 4),
    date(2021, 1, 5),
    "ABCQ",
    "",
    "Market Center Change Delisted from NYSE",
    "Example Common",
    "",
    "",
    date(2021, 1, 4),
)
FINAL = replace(
    MOVE,
    reference="103",
    reason="Liquidation/Final Distribution",
    cash="1.31",
    effective=date(2023, 10, 4),
    announced=datetime(2023, 10, 2),
    distribution="21",
    action="DC",
)
PAID = Decision("abc", "103", "ABCQ", "FINRA 103", date(2023, 10, 4), "final_cash", Decimal("1.31"))


def test_new_list_id_replaces_partial_payment_even_if_last_correction_removes_ex_date():
    source = {
        "OTCDailyListID": 104,
        "dailyListDatetime": "2023-10-05 09:00:00",
        "oldSymbolCode": "ABCQ",
        "newSymbolCode": "ABCQ",
        "calendarDay": "2023-10-05",
        "oldSecurityDescription": "Example Common",
        "commentText": "Pay date revised",
        "exDate": None,
        "dailyListReasonDescription": FINAL.reason,
        "cashAmountText": "1.31",
        "paymentDate": "2023-10-03 00:00:00",
        "dailyListEventCode": "DC",
        "dividendMasterID": 21,
    }
    (correction,) = finra.parse_page(json.dumps([source]).encode())
    assert correction.effective is None and correction.payment == date(2023, 10, 3)
    assert correction.distribution == FINAL.distribution
    partial = replace(FINAL, reference="102", cash="0.52", announced=datetime(2023, 9, 29))
    assert reconcile(MOVE, [], FINAL, PAID, [FINAL, partial]) == 1.31
    with pytest.raises(ValueError, match="superseded"):
        reconcile(MOVE, [partial], FINAL, PAID, [FINAL, partial])
    with pytest.raises(ValueError, match="superseded"):
        reconcile(MOVE, [], FINAL, PAID, [correction, FINAL])
    with pytest.raises(ValueError, match="cancelled"):
        cancelled = replace(FINAL, action="DD")
        reconcile(MOVE, [], cancelled, PAID, [cancelled])
    with pytest.raises(ValueError, match="Ambiguous"):
        reconcile(MOVE, [], FINAL, PAID, [FINAL, replace(FINAL, reference="104")])


def test_dividends_use_units_on_their_own_dates_and_final_is_counted_once():
    first = replace(
        FINAL,
        reference="101",
        distribution="19",
        reason="Cash Dividend Special",
        effective=date(2021, 4, 5),
        cash="0.20",
    )
    split = replace(
        FINAL,
        reference="102",
        distribution="20",
        reason="Reverse Split/CUSIP Change",
        effective=date(2022, 4, 5),
        reverse="1:750",
        cash="",
    )
    last = replace(
        first, reference="104", distribution="22", effective=date(2023, 1, 2), cash="0.19"
    )
    tape = [FINAL, first, split, last]
    assert reconcile(MOVE, [last, split, first], FINAL, PAID, tape) == 0.202
    with pytest.raises(ValueError, match="Omitted"):
        reconcile(MOVE, [split, first], FINAL, PAID, tape)
    with pytest.raises(ValueError, match="Repeated"):
        reconcile(MOVE, [first, last, split, last], FINAL, PAID, tape)
    for ratio in ("750:1", ""):
        odd = replace(split, forward=ratio, reverse="1:750" if ratio else "")
        with pytest.raises(ValueError, match="holder-dependent"):
            reconcile(MOVE, [odd], FINAL, PAID, [odd, FINAL])
    with pytest.raises(ValueError, match="rate differs"):
        reconcile(MOVE, [], FINAL, replace(PAID, rate=Decimal("1.32")), [FINAL])


def test_nontransferable_subscription_needs_an_explicit_expiry_finding():
    rights = replace(
        FINAL,
        reference="101",
        reason="Ex Rights",
        distribution="20",
        effective=None,
        payment=None,
        cash="",
    )
    with pytest.raises(ValueError, match="Omitted"):
        reconcile(MOVE, [], FINAL, PAID, [rights, FINAL])
    decided = replace(PAID, expired_rights="101")
    assert reconcile(MOVE, [], FINAL, decided, [rights, FINAL]) == 1.31
    with pytest.raises(ValueError, match="Unmatched"):
        reconcile(MOVE, [], FINAL, decided, [FINAL])


def ledger(final, outcome, amount):
    return pl.DataFrame(
        [
            dict(
                security_id="abc",
                last_trade=date(2021, 1, 4),
                symbol="ABC",
                first_otc=MOVE.effective,
                first_symbol=MOVE.symbol,
                otc_symbol=final.symbol,
                notice_date=final.effective,
                notice_id=final.reference,
                evidence="FINRA 100 | UPC 09-26",
                outcome=outcome,
                proceeds=amount,
                new_shares=None,
                new_symbol=None,
                recipient_id=None,
                published=date(2026, 1, 14),
                source="finra",
            )
        ]
    )


def test_cancellation_requires_matching_class_document_and_publication_date():
    final = replace(
        FINAL, reason="Bankruptcy Plan Effective/Shares Cancelled", cash="", distribution=""
    )
    frame = ledger(final, "no_recovery", 0.0)
    decision = replace(
        PAID,
        document="UPC 09-26",
        published=date(2026, 1, 14),
        finding="no_distribution",
        rate=Decimal(0),
    )
    validate_review(frame, [MOVE, final], decisions=[decision])
    for wrong in (
        replace(decision, symbol="ABCPQ"),
        replace(decision, security_id="different"),
        replace(decision, notice_id="109"),
        replace(decision, document="UPC 01-26"),
        replace(decision, published=date(2026, 1, 15)),
        replace(decision, finding="unresolved"),
        replace(decision, rate=Decimal("0.001")),
    ):
        with pytest.raises(ValueError):
            validate_review(frame, [MOVE, final], decisions=[wrong])
    with pytest.raises(ValueError, match="Missing OTC decision"):
        validate_review(frame, [MOVE, final])


def test_plan_cash_is_neither_a_zero_nor_a_preferred_payment():
    final = replace(
        FINAL,
        reason="Bankruptcy Plan Effective Shares Cancelled/Distribution",
        cash="",
        distribution="",
        comment="Full & Final Distribution",
    )
    frame = ledger(final, "liquidation", 0.00092469)
    decision = replace(PAID, document="UPC 09-26", rate=Decimal("0.00092469"))
    validate_review(frame, [MOVE, final], decisions=[decision])
    with pytest.raises(ValueError, match="Proceeds"):
        validate_review(
            ledger(final, "liquidation", 0.02425222), [MOVE, final], decisions=[decision]
        )
    for comment in ("Partial", "Holders may receive warrants", "Expected cash", "Not final"):
        with pytest.raises(ValueError, match="Unresolved"):
            validate_review(frame, [MOVE, replace(final, comment=comment)], decisions=[decision])


def test_senior_notes_cannot_take_the_issuers_common_stock_treatment():
    notes = replace(MOVE, name="Example SR NT 06/23/2050")
    with pytest.raises(ValueError, match="Non-common"):
        reconcile(notes, [], FINAL, PAID, [notes, FINAL])


def test_follow_late_bankruptcy_through_multiple_renames_and_stop_at_reuse():
    rename = replace(
        MOVE, reference="101", reason="Symbol Change", successor="XYZ", effective=date(2021, 1, 6)
    )
    bankruptcy = replace(
        rename, reference="102", symbol="XYZ", successor="XYZQ", effective=date(2023, 10, 2)
    )
    terminal = replace(FINAL, symbol="XYZQ", reason="Bankruptcy Plan Effective/Shares Cancelled")
    other = replace(terminal, reference="104", symbol=MOVE.symbol, distribution="22")
    listing = replace(MOVE, reference="105", symbol="XYZ", effective=date(2022, 1, 1))
    feed = [terminal, other, bankruptcy, rename, MOVE]
    assert finra.holding_path(MOVE, feed) == [rename, bankruptcy, terminal]
    assert finra.holding_path(MOVE, [*feed, listing]) == [rename]
    with pytest.raises(ValueError, match="market transfer"):
        finra.holding_path(terminal, feed)


def test_residual_zero_does_not_erase_a_prior_distribution():
    first = replace(
        FINAL,
        reference="101",
        distribution="19",
        reason="Cash Dividend Regular",
        effective=date(2021, 4, 5),
        cash="0.01",
    )
    final = replace(
        FINAL, reason="Bankruptcy Plan Effective/Shares Cancelled", cash="", distribution=""
    )
    frame = ledger(final, "liquidation", 0.01).with_columns(
        pl.lit("FINRA 100 | FINRA 101 | UPC 09-26").alias("evidence")
    )
    decision = replace(PAID, document="UPC 09-26", finding="no_distribution", rate=Decimal(0))
    validate_review(frame, [MOVE, first, final], decisions=[decision])
    with pytest.raises(ValueError, match="Omitted"):
        validate_review(
            ledger(final, "no_recovery", 0.0), [MOVE, first, final], decisions=[decision]
        )
    with pytest.raises(ValueError, match="does not support"):
        validate_review(
            frame.with_columns(pl.lit("no_recovery").alias("outcome")),
            [MOVE, first, final],
            decisions=[decision],
        )


def test_reannounced_split_drives_both_ticker_path_and_entitlement():
    split = replace(
        FINAL,
        reference="101",
        distribution="22",
        action="DA",
        reverse="1:12",
        announced=datetime(2021, 6, 1, 9),
        effective=date(2021, 6, 7),
        reason="Reverse Split/CUSIP Change",
        successor="ABCD",
        cash="",
    )
    withdrawn = replace(
        split, reference="102", successor="", action="DD", announced=datetime(2021, 6, 1, 10)
    )
    revised = replace(split, distribution="23", reference="104", announced=datetime(2021, 6, 2))
    back = replace(
        MOVE,
        reference="105",
        reason="Symbol Change",
        symbol="ABCD",
        successor="ABCQ",
        effective=date(2021, 7, 7),
    )
    tape = [FINAL, back, revised, split, withdrawn]
    assert finra.holding_path(MOVE, tape) == [revised, back, FINAL]
    assert reconcile(MOVE, [revised, back], FINAL, PAID, tape) == pytest.approx(1.31 / 12)
    assert finra.holding_path(MOVE, [split, withdrawn, back]) == []


def test_vesting_order_requires_both_original_class_and_completion():
    final = replace(FINAL, reason="Acquisition/Merger/Amalgamation", distribution="", cash="")
    terms, close = b"Original common extinguished", b"Closing certified"
    documents = {"Order 1": terms, "Monitor 2": close}
    proof = ClassProof(
        "abc",
        "103",
        "ABCQ",
        "Case 22",
        "Class 7A",
        "original_common",
        Citation("Order 1", date(2024, 6, 1), hashlib.sha256(terms).hexdigest()),
        Citation("Monitor 2", date(2024, 8, 10), hashlib.sha256(close).hexdigest()),
        date(2024, 8, 9),
        "vesting_without_consideration",
        Decimal("0"),
        False,
    )

    def check(p, *, originals=documents, published=date(2024, 8, 10), amount="0"):
        decision = replace(
            PAID,
            document=p.reference,
            published=published,
            finding="no_distribution",
            rate=Decimal(amount),
            proof=p,
        )
        record = ledger(final, "no_recovery", 0.0).with_columns(
            pl.lit(f"FINRA 100 | Order 1 | Monitor 2 | {p.reference}").alias("evidence")
        )
        validate_review(record, [MOVE, final], decisions=[decision], documents=originals)
        return record, decision

    row, decision = check(proof)
    with pytest.raises(ValueError, match="class proof"):
        validate_review(row, [MOVE, final])
    with pytest.raises(ValueError, match="Changed evidence"):
        check(proof, originals={**documents, "Monitor 2": b"superseded"})
    with pytest.raises(ValueError, match="archived"):
        check(proof, originals={})
    with pytest.raises(ValueError, match="Premature"):
        check(proof, published=date(2024, 8, 9))
    with pytest.raises(ValueError, match="original class"):
        check(replace(proof, beneficiary="creditor"))
    with pytest.raises(ValueError, match="another holding"):
        check(replace(proof, security_id="different"))
    with pytest.raises(ValueError, match="Unresolved"):
        check(replace(proof, residual_rights=True))
    with pytest.raises(ValueError, match="Unresolved"):
        pending = replace(proof, treatment="open")
        reconcile(
            MOVE, [], final, replace(decision, proof=pending, document=pending.reference), [final]
        )
    with pytest.raises(ValueError, match="Independent"):
        check(replace(proof, completion=proof.terms))
    with pytest.raises(ValueError, match="Changed class proof"):
        reconcile(
            MOVE, [], final, replace(decision, proof=replace(proof, share_class="7B")), [final]
        )
    with pytest.raises(ValueError, match="Wrong terminal notice"):
        check(replace(proof, treatment="no_distribution"))
    with pytest.raises(ValueError, match="USD amount"):
        check(replace(proof, usd_per_share=None))


def test_fixed_cash_proof_does_not_replace_interim_dividends():
    final = replace(FINAL, reason="Acquisition/Merger/Amalgamation", distribution="", cash="")
    first = replace(
        FINAL,
        reference="101",
        cash="0.05",
        distribution="11",
        reason="Cash Dividend Special",
        effective=date(2021, 3, 3),
    )
    second = replace(first, reference="102", distribution="12", effective=date(2022, 4, 4))
    proof = ClassProof(
        "abc",
        "103",
        "ABCQ",
        "Agreement",
        "Common",
        "original_common",
        Citation("Terms", date(2023, 1, 1), "1" * 64),
        Citation("Close", date(2023, 10, 4), "2" * 64),
        final.effective,
        "fixed_cash",
        Decimal(2),
        False,
    )
    decision = replace(PAID, proof=proof, document=proof.reference, rate=Decimal(2))
    tape = [first, second, final]
    assert reconcile(MOVE, [first, second], final, decision, tape) == 2.10
    with pytest.raises(ValueError, match="USD amount"):
        reconcile(MOVE, [first, second], final, replace(decision, rate=Decimal("2.10")), tape)
    with pytest.raises(ValueError, match="Unresolved terminal"):
        reconcile(
            MOVE, [first, second], replace(final, comment="Initial partial payment"), decision, tape
        )


def test_follow_notices_fetches_a_second_hop_and_stops_before_ticker_reuse(monkeypatch):
    first = replace(
        MOVE, reference="101", reason="Symbol Change", successor="B", effective=date(2021, 2, 1)
    )
    second = replace(first, reference="102", symbol="B", successor="C", effective=date(2021, 3, 1))
    end = replace(FINAL, reason="Company Going Private", symbol="C", action="SD", distribution="")
    reused = replace(second, reference="104", symbol="C", successor="D", effective=date(2024, 1, 1))
    calls = []

    def lookup(fetcher, symbols):
        calls.append(set(symbols))
        return [
            r
            for r in (MOVE, first, second, end, reused)
            if r.symbol in symbols or r.successor in symbols
        ]

    monkeypatch.setattr(finra, "notices", lookup)
    tape = finra.follow_notices(None, [MOVE])
    assert finra.holding_path(MOVE, tape) == [first, second, end]
    assert calls == [{"ABCQ"}, {"B"}, {"C"}]
    with pytest.raises(ValueError, match="revised"):
        finra.follow_notices(None, [replace(MOVE, name="Different issuer")])


def test_tracker_distinguishes_cash_from_pending_worthless_and_stock_elections():
    pending = b"<p>Example (ABCQ) was delisted pending a stock liquidation.</p>"
    title = b"<h2>October 4, 2023</h2>"
    paid = (
        b"<p>Example (ABCQ) performed a cash merger at $0.8360 per share on October 4, 2023. "
        b"This means your shares were removed and you were credited $0.8360 per share to your Robinhood account.</p>"
    )
    html = (
        title
        + pending
        + title
        + paid
        + paid
        + b"<p>Other (XYZ) was declared worthless.</p><p>Another (DEF) performed a stock merger.</p>"
    )
    records = broker.parse_tracker(html)
    assert [r.usd for r in records] == [None, Decimal("0.8360"), None, None]
    assert broker.cash_notice(records, "ABCQ", FINAL.effective, Decimal("0.83601099")) == records[1]
    with pytest.raises(ValueError, match="differs"):
        broker.cash_notice(records, "ABCQ", FINAL.effective, Decimal("1.15"))
    with pytest.raises(ValueError, match="ambiguous"):
        broker.cash_notice([*records, records[1]], "ABCQ", FINAL.effective, Decimal("0.836"))
    assert broker.parse_tracker(title + paid.replace(b"October 4", b"October 3"))[0].usd is None
    with pytest.raises(ValueError, match="No dated"):
        broker.parse_tracker(paid)


@pytest.mark.parametrize(
    "reason,comment,outcome",
    [
        ("Bankruptcy Plan Effective/Shares Cancelled", "", "liquidation"),
        ("Redemption", "Redemption of common shares", "liquidation"),
        ("Other", "Liquidation. Cash per share", "liquidation"),
        ("Company Going Private", "Approximate cash price", "cash_merger"),
    ],
)
def test_deleted_ticker_needs_corroborated_final_rate(reason, comment, outcome):
    day = FINAL.effective
    final = replace(FINAL, reason=reason, comment=comment, action="SD", cash="", distribution="")
    body = (
        b"<h2>October 4, 2023</h2><p>Example (ABCQ) was liquidated. "
        b"This means that shares were removed and shareholders will receive $1.3100 per share in cash.</p>"
    )
    line = broker.parse_tracker(body)[0]
    terms = b"Final public common treatment"
    proof = ClassProof(
        "abc",
        "103",
        "ABCQ",
        "Case",
        "Public common",
        "original_common",
        Citation("Terms", day, hashlib.sha256(terms).hexdigest()),
        Citation(line.reference, day, hashlib.sha256(line.record()).hexdigest()),
        day,
        "fixed_cash",
        Decimal("1.31"),
        False,
    )
    evidence = " | ".join(["FINRA 100", "Terms", line.reference, proof.reference])
    frame = ledger(final, outcome, 1.31).with_columns(pl.lit(evidence).alias("evidence"))
    decision = replace(PAID, proof=proof, document=proof.reference)
    files = {"Terms": terms, line.reference: line.record(), broker.URL: body}
    assert finra.holding_path(MOVE, [MOVE, final]) == [final]
    validate_review(frame, [MOVE, final], decisions=[decision], documents=files)
    for conflict in (body.replace(b"ABCQ", b"OTHER"), body.replace(b"1.3100", b"1.3200")):
        with pytest.raises(ValueError, match="broker"):
            validate_review(
                frame,
                [MOVE, final],
                decisions=[decision],
                documents={**files, broker.URL: conflict},
            )
    if reason == "Company Going Private":
        with pytest.raises(ValueError, match="going-private"):
            validate_review(
                frame,
                [MOVE, replace(final, comment="Reverse split. Fractional shares only.")],
                decisions=[decision],
                documents=files,
            )
    elif reason == "Other":
        assert not finra.holding_path(MOVE, [MOVE, replace(final, comment="Description update")])
    else:
        with pytest.raises(ValueError, match="Wrong terminal"):
            validate_review(ledger(final, outcome, 1.31), [MOVE, final], decisions=[PAID])


def test_registered_cash_out_is_sensitive_to_basis_and_exact_boundary():
    for limit, rate in ((49, "30"), (299, "2.49"), (249, "0.50")):
        branch = CashOut("registered", limit, Decimal(rate))
        assert branch.cash("registered", limit) == limit * Decimal(rate)
        assert not branch.applies("registered", limit + 1)
        with pytest.raises(ValueError, match="Other branch"):
            branch.cash("registered", limit + 1)
        with pytest.raises(ValueError, match="basis"):
            branch.cash("participant", limit)
        for size in (0, -1, True, 1.5, None):
            with pytest.raises(ValueError, match="whole"):
                branch.applies("registered", size)
    formula = CashOut("registered", 2000, None)
    assert formula.applies("registered", 2000)
    assert not formula.applies("registered", 2001)
    with pytest.raises(ValueError, match="Unconfirmed"):
        formula.cash("registered", 2000)


def test_non_electing_default_binds_eligibility_and_cannot_assume_a_waiver():
    final = replace(
        FINAL,
        reason="Bankruptcy Plan Effective/Shares Cancelled",
        cash="",
        distribution="",
        comment="Holders may opt in to the settlement.",
    )
    opt = Election("opt_in", "Sign release by deadline", "Warrant pool", True, False)
    docs = {
        "SEC 0001234567-23-000001": b"No distribution except signed releases",
        "UPC 12-23": b"Effective and original common extinguished",
    }
    terms, completion = [
        Citation(key, final.effective, hashlib.sha256(body).hexdigest())
        for key, body in docs.items()
    ]
    proof = ClassProof(
        "abc",
        "103",
        "ABCQ",
        "Case 1",
        "Old common",
        "original_common",
        terms,
        completion,
        final.effective,
        "no_distribution",
        Decimal(0),
        False,
        opt,
    )

    def check(p, label="Holder non-electing | "):
        d = replace(PAID, proof=p, document=p.reference, finding="no_distribution", rate=Decimal(0))
        evidence = f"FINRA 100 | {terms.reference} | {completion.reference} | {label}{p.reference}"
        frame = ledger(final, "no_recovery", 0.0).with_columns(pl.lit(evidence).alias("evidence"))
        validate_review(frame, [MOVE, final], decisions=[d], documents=docs)

    check(proof)
    with pytest.raises(ValueError, match="holder assumption"):
        check(proof, "")
    with pytest.raises(ValueError, match="election review"):
        check(replace(proof, election=None), "")
    for option in (
        replace(opt, mechanism="opt_out"),
        replace(opt, mechanism="prorated"),
        replace(opt, mechanism="documentation"),
        replace(opt, uniform_default=False),
        replace(opt, transferable_choice=True),
        replace(opt, alternative=""),
    ):
        changed = replace(proof, election=option)
        assert changed.reference != proof.reference
        with pytest.raises(ValueError, match="holder eligibility"):
            check(changed)
    with pytest.raises(ValueError, match="confirmation"):
        check(replace(proof, treatment="fixed_cash"))


def test_escrow_cash_is_settled_only_with_a_linked_later_liquidation():
    body = b"""
    <h2>October 5, 2023</h2>
    <p>Example (ABCQ) performed a cash merger. This means that shares were removed and
    shareholders will receive $0.0383 per share in cash. Shareholders will also receive
    an Escrow CUSIP (ABCQ^), which represents the right to receive future distributions.</p>
    <h2>April 14, 2024</h2><p>Example escrow (ABCQ^) was liquidated. This means that
    shares were removed and shareholders will receive $0.01815911 per share in cash.</p>"""
    history = broker.parse_tracker(body)
    day = date(2024, 4, 14)
    amount = Decimal("0.05645911")
    pair = broker.escrow_payment(history, "ABCQ", FINAL.effective, day, amount)
    assert pair.initial == Decimal("0.0383") and pair.final == Decimal("0.01815911")
    assert pair.opening.usd is None
    for bad in (
        history[:1],
        history[1:],
        history + [history[-1]],
        broker.parse_tracker(body.replace(b"ABCQ^", b"ABCD^", 1)),
        broker.parse_tracker(body.replace(b"0.01815911", b"0.01815910")),
        broker.parse_tracker(body.replace(b"2024", b"2023")),
        broker.parse_tracker(body.replace(b"was liquidated", b"expired worthless")),
    ):
        with pytest.raises(ValueError, match="escrow|Escrow"):
            broker.escrow_payment(bad, "ABCQ", FINAL.effective, day, amount)
    final = replace(
        FINAL,
        reason="Acquisition/Merger/Amalgamation",
        cash="",
        distribution="",
        comment="Cash plus Litigation Trust Interests",
    )
    files = {
        "Terms": b"One per common",
        "Sale": b"All claims sold",
        broker.URL: body,
        pair.reference: pair.record(),
    }
    terms, closing, cash = [
        Citation(k, d, hashlib.sha256(files[k]).hexdigest())
        for k, d in [("Terms", final.effective), ("Sale", day), (pair.reference, day)]
    ]
    proof = ClassProof(
        "abc",
        "103",
        "ABCQ",
        "Merger",
        "Common",
        "original_common",
        terms,
        closing,
        final.effective,
        "cash_with_escrow",
        amount,
        False,
        confirmation=cash,
    )
    decision = replace(PAID, proof=proof, document=proof.reference, published=day, rate=amount)
    frame = ledger(final, "cash_merger", float(amount)).with_columns(
        pl.lit(f"FINRA 100 | Terms | Sale | {pair.reference} | {proof.reference}").alias("evidence")
    )
    validate_review(frame, [MOVE, final], decisions=[decision], documents=files)
    with pytest.raises(ValueError, match="escrow"):
        reconcile(MOVE, [], final, PAID, [final])
    with pytest.raises(ValueError, match="Unresolved terminal"):
        reconcile(
            MOVE, [], replace(final, comment=final.comment + " and warrants"), decision, [final]
        )
    with pytest.raises(ValueError, match="Premature"):
        reconcile(MOVE, [], final, replace(decision, published=final.effective), [final])
    with pytest.raises(ValueError, match="Escrow"):
        validate_review(
            frame,
            [MOVE, final],
            decisions=[decision],
            documents={**files, broker.URL: body.replace(b"0.0383", b"0.0384")},
        )


def test_standalone_escrow_credit_does_not_establish_a_parent_rate():
    body = b"""<h2>May 1, 2025</h2><p>Old issuer escrow (ABCQ^) performed a liquidation
    at $0.3798 per share. This means your shares were removed and you were credited
    $0.3798 per share to your Robinhood account.</p>"""
    history = broker.parse_tracker(body)
    day = date(2025, 5, 1)
    amount = Decimal("0.3798")
    assert broker.cash_notice(history, "ABCQ^", day, amount).usd == amount
    assert broker.parse_tracker(body.replace(b"0.3798", b"0.3799", 1))[0].usd is None
    with pytest.raises(ValueError, match="broker"):
        broker.cash_notice(history, "ABCQ", day, amount)
    with pytest.raises(ValueError, match="escrow"):
        broker.escrow_payment(history, "ABCQ", FINAL.effective, day, amount)


@pytest.mark.parametrize(
    "comment",
    ["Holders may elect cash", "opt out by Friday", "Fewer than 50 shares", "Odd-lot holders only"],
)
def test_unreviewed_position_terms_block_a_cash_rate(comment):
    final = replace(FINAL, comment=comment)
    with pytest.raises(ValueError, match="election review|terminal"):
        reconcile(MOVE, [], final, PAID, [final])
