"""A delivered warrant has a value before any subsequent holder decision."""

from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal as D
from hashlib import sha256

import polars as pl
import pytest

from usequity.datasets.otc_settlements.broker import BrokerNotice
from usequity.datasets.otc_settlements.finra import Notice
from usequity.datasets.otc_settlements.proof import Citation
from usequity.datasets.otc_settlements.review import validate_review
from usequity.datasets.otc_settlements.warrants import Delivery, FairValue, WarrantPackage

LAST, MOVE, END, PUB = (date(2020, 1, i) for i in range(1, 5))
DOCS = {
    "SEC 0000000001-20-000001": b"issue",
    "SEC 0000000001-20-000002": b"value",
    "UPC 1-20": b"rates",
}
ISSUE, MARK, TERMS = (Citation(k, PUB, sha256(v).hexdigest()) for k, v in DOCS.items())
START = Notice(
    "1",
    datetime(2020, 1, 2),
    MOVE,
    "TQ",
    "",
    "Market Center Change Delisted from NYSE",
    "T Common Stock",
    "",
    "0",
    MOVE,
)
FINAL = replace(
    START,
    reference="2",
    action="SD",
    effective=END,
    reason="Bankruptcy Plan Effective Shares Cancelled/Distribution",
    comment="Holder receives 0.02 warrants per share.",
)
W = Delivery("NW", "warrant", D(".02"))
S = Delivery("N", "stock", D(".01"))
PACKAGE = WarrantPackage(
    "id",
    "T",
    LAST,
    ("1", "2"),
    END,
    (S, W),
    (FairValue(("N",), D(1200), 100), FairValue(("NW",), D(3), 1)),
    True,
    False,
    "Common allocation only",
    ISSUE,
    MARK,
    (TERMS,),
)


def check(review=PACKAGE, feed=(START, FINAL), docs=DOCS, **changes):
    row = dict(
        security_id="id",
        symbol="T",
        last_trade=LAST,
        first_otc=MOVE,
        first_symbol="TQ",
        notice_id="2",
        notice_date=END,
        otc_symbol="TQ",
        evidence=(review or PACKAGE).evidence,
        outcome="property_estimate",
        source="finra",
        proceeds=0.18,
        new_symbol=None,
        new_shares=None,
        recipient_id=None,
        published=PUB,
    )
    validate_review(
        pl.DataFrame([row | changes]), feed, decisions=[review] if review else None, documents=docs
    )


def test_weight_each_instrument_once_before_account_rounding():
    assert PACKAGE.value() == D(".18")
    check()
    check(replace(PACKAGE, last_trade=END), last_trade=END)
    joint = replace(
        PACKAGE,
        deliveries=(W, replace(W, instrument="B", rate=D(".013"))),
        valuations=(FairValue(("NW", "B"), D(180), 1000, "old_common"),),
    )
    assert joint.value() == D(".18")
    check(joint)
    with pytest.raises(ValueError, match="pool"):
        replace(joint, valuations=(replace(joint.valuations[0], basis="issued"),)).value()


@pytest.mark.parametrize(
    "changes",
    [
        dict(residual_rights=True),
        dict(uniform_common=False),
        dict(reconciliation=""),
        dict(deliveries=(W, W)),
        dict(deliveries=(S,)),
        dict(deliveries=(W,)),
        dict(valuations=PACKAGE.valuations[:1]),
        dict(valuations=PACKAGE.valuations * 2),
        dict(valuations=(FairValue(("creditor",), D(10), 1),)),
        dict(valuations=(FairValue(("NW",), D("NaN"), 1),)),
        dict(valuations=(FairValue(("NW",), D(3), 0),)),
        dict(deliveries=(replace(W, rate=D("Infinity")), S)),
        dict(supporting=()),
        dict(valuation=ISSUE),
        dict(issuance=replace(ISSUE, published=MOVE)),
        dict(path=("1", "3", "2")),
        dict(path=("1", "1", "2")),
    ],
)
def test_reject_incomplete_or_ineligible_review(changes):
    with pytest.raises(ValueError):
        check(replace(PACKAGE, **changes))


def test_review_is_bound_to_notices_and_archives():
    with pytest.raises(ValueError, match="Missing warrant package"):
        check(None)
    with pytest.raises(ValueError, match="Changed evidence"):
        check(docs=DOCS | {MARK.reference: b"other"})
    for changes in (
        dict(published=END),
        dict(symbol="Y"),
        dict(proceeds=0),
        dict(proceeds=1.18),
        dict(new_shares=1),
        dict(evidence="FINRA 1"),
        dict(outcome="liquidation"),
    ):
        with pytest.raises(ValueError):
            check(**changes)
    for altered in (
        dict(cash="1"),
        dict(forward="2"),
        dict(comment="0.03 warrants"),
        dict(comment="Electing holders only"),
        dict(name="T Preferred"),
        dict(action="SC"),
    ):
        with pytest.raises(ValueError):
            check(feed=(START, replace(FINAL, **altered)))
    with pytest.raises(ValueError, match="Conflicting action"):
        check(
            feed=(START, replace(START, reference="3", reason="Cash Dividend", cash=".01"), FINAL)
        )


def test_separate_broker_postings_must_fully_reconcile():
    stock = BrokerNotice(
        END,
        "TQ",
        "Test",
        "performed a stock merger. Shareholders will receive 0.01 shares of N for each share of TQ previously held.",
        None,
    )
    warrant = replace(
        stock,
        day=PUB,
        description="distributed warrants. Shareholders received 0.02 NW warrants for each TQ share previously held.",
    )
    PACKAGE.check_broker([stock, warrant], "TQ", PUB)
    for rows in (
        [stock],
        [warrant],
        [stock, warrant, warrant],
        [stock, replace(warrant, description=warrant.description.replace("0.02", "0.2"))],
        [stock, replace(warrant, description=warrant.description + " Or cash.")],
        [replace(stock, description=stock.description.replace("of N", "of XX")), warrant],
    ):
        with pytest.raises(ValueError):
            PACKAGE.check_broker(rows, "TQ", PUB)
