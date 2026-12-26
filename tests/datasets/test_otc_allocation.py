"""Account allocations and two different generations of OTC common shares."""

import hashlib
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal as D

import polars as pl
import pytest

from usequity.datasets.otc_settlements import broker
from usequity.datasets.otc_settlements.bridge import StockBridge
from usequity.datasets.otc_settlements.finra import Notice
from usequity.datasets.otc_settlements.holders import Allocation, whole_units
from usequity.datasets.otc_settlements.proof import Citation
from usequity.datasets.otc_settlements.review import validate_review

DAYS = [date(2021, 1, i) for i in range(1, 8)]


def test_exchange_uses_final_allocation_and_pays_interim_on_all_old_shares():
    terms = (D("21.25"), D("1.25"))
    assert Allocation(10, 2, 8).proceeds(*terms, interim=D(".10")) == (D("43.5"), 10)
    assert Allocation(10, 0, 10).proceeds(*terms) == (0, D("12.5"))
    for qty in [(None, 10), (2, None), (2, 10), (1, 8), (False, 10), (-1, 11)]:
        with pytest.raises(ValueError):
            Allocation(10, *qty).proceeds(*terms)
    with pytest.raises(ValueError):
        Allocation(10, 2, 8).proceeds(*terms, interim=D("NaN"))


def test_round_each_position_before_next_exchange():
    assert [whole_units(q, D(".003940838"), "nearest") for q in (100, 126, 127)] == [0, 0, 1]
    assert whole_units(1, D(".5"), "nearest") == 1
    assert whole_units(250, D(".13472468"), "up") == 34
    assert whole_units(2001, D(".002319"), "down") == 4
    for args in [(True, D(1), "up"), (2, D(1), "unknown"), (3, D("NaN"), "down")]:
        with pytest.raises(ValueError):
            whole_units(*args)


def test_stock_record_is_specific_to_broker_date_class_ratio_and_leg():
    text = (
        "performed a stock merger. Shareholders will receive 1.2500 new shares of AC "
        "for each old share of TC previously held. Fractional shares will be retained."
    )
    row = broker.BrokerNotice(DAYS[2], "TC", "Test", text, None)
    lookup = ("TC", DAYS[2], "AC", D("1.25"))
    assert broker.stock_notice([row], *lookup) == row
    for rows in (
        [replace(row, day=DAYS[3])],
        [row, row],
        [replace(row, description=text + " Or cash.")],
        [replace(row, description=text.replace("of TC", "of XX"))],
    ):
        with pytest.raises(ValueError):
            broker.stock_notice(rows, *lookup)
    for target, rate in [("XX", D("1.25")), ("AC", D("1.25001"))]:
        with pytest.raises(ValueError):
            broker.stock_notice([row], "TC", DAYS[2], target, rate)


def _notice(i, symbol, reason, comment=""):
    day = DAYS[i]
    return Notice(
        str(i),
        datetime.combine(day, datetime.min.time()),
        day,
        symbol,
        "",
        reason,
        "Issuer Common Stock",
        comment,
        "",
        day,
    )


FEED = [
    _notice(1, "TQ", "Market Center Change Delisted from NASDAQ"),
    _notice(
        2,
        "TQ",
        "Bankruptcy Plan Effective Shares Cancelled/Distribution",
        "Distribution of .003940838 of new common stock per $1000 of original securities",
    ),
    _notice(3, "T", "Addition"),
    _notice(4, "T", "Acquisition/Merger/Amalgamation", "Holders receive 0.51 shares of Acquirer"),
]
DOCS = {
    "UPC 11-21": b"terms",
    "SEC 0000000001-21-000001": b"issuance",
    "SEC 0000000001-21-000002": b"closing",
}
BRIDGE = StockBridge(
    "first",
    "T",
    DAYS[0],
    "1",
    "2",
    "3",
    "4",
    "acquirer",
    "ACQ",
    D(".003940838"),
    D(".51"),
    True,
    False,
    "UPC per share, issuer confirmed delivery",
    *(Citation(k, DAYS[5], hashlib.sha256(v).hexdigest()) for k, v in DOCS.items()),
)


def _row(proof=BRIDGE, **changes):
    return pl.DataFrame(
        [
            dict(
                security_id="first",
                last_trade=DAYS[0],
                symbol="T",
                first_otc=DAYS[1],
                first_symbol="TQ",
                otc_symbol="T",
                notice_id="4",
                notice_date=DAYS[4],
                published=DAYS[5],
                source="finra",
                outcome="stock_merger",
                proceeds=0.0,
                evidence=proof.evidence,
                new_symbol="ACQ",
                new_shares=0.00200982738,
                recipient_id="acquirer",
            )
            | changes
        ]
    )


def test_common_replacement_requires_all_legs_and_archived_delivery():
    validate_review(_row(), FEED, decisions=[BRIDGE], documents=DOCS)
    with pytest.raises(ValueError):
        validate_review(_row(), FEED)
    for change in (
        {"new_shares": 0.51},
        {"recipient_id": "first"},
        {"published": DAYS[4]},
        {"evidence": BRIDGE.evidence[:-1]},
        {"proceeds": 1.0},
        {"last_trade": DAYS[1]},
    ):
        with pytest.raises(ValueError):
            validate_review(_row(**change), FEED, decisions=[BRIDGE], documents=DOCS)
    for docs in ({}, DOCS | {"UPC 11-21": b"changed"}):
        with pytest.raises(ValueError):
            validate_review(_row(), FEED, decisions=[BRIDGE], documents=docs)
    for proof in (
        replace(BRIDGE, residual_rights=True),
        replace(BRIDGE, uniform_common=False),
        replace(BRIDGE, unit_review=""),
        replace(BRIDGE, completion=BRIDGE.delivery),
    ):
        with pytest.raises(ValueError):
            validate_review(_row(proof), FEED, decisions=[proof], documents=DOCS)


def test_conflicting_terms_missing_actions_and_mixed_elections_stop_import():
    for event in (
        replace(FEED[1], name="Issuer Notes"),
        replace(FEED[1], comment="0.5 shares"),
        replace(FEED[2], effective=DAYS[1]),
        replace(FEED[3], comment="0.51 shares or cash"),
        replace(FEED[3], comment="0.51 shares plus warrants"),
    ):
        events = [event if e.reference == event.reference else e for e in FEED]
        with pytest.raises(ValueError):
            validate_review(_row(), events, decisions=[BRIDGE], documents=DOCS)
    for events in (
        FEED[1:],
        FEED + [replace(FEED[2], reference="5", reason="Cash Dividend Regular")],
    ):
        with pytest.raises(ValueError):
            validate_review(_row(), events, decisions=[BRIDGE], documents=DOCS)
    legacy = _row(evidence="FINRA 1", otc_symbol="TQ")
    for comment in ("0.51 shares or cash", "subject to proration", "each holder may elect"):
        with pytest.raises(ValueError, match="allocation"):
            validate_review(legacy, [FEED[0], replace(FEED[3], symbol="TQ", comment=comment)])
