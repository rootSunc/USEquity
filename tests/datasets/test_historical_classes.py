"""Archived listing evidence must not transfer a reused ticker's history."""

from datetime import date

import polars as pl
import pytest

from usequity.datasets.securities import history
from usequity.datasets.securities.source import ATTRIBUTES_SCHEMA, SECURITIES_SCHEMA

A = date(2016, 1, 4)
B = date(2017, 3, 1)
C = date(2025, 1, 2)
D = date(2025, 2, 28)
OLD = "BBG000000001"
NEW = "BBG000000002"


def security():
    return pl.DataFrame(
        [
            dict(
                symbol="ABC",
                security_id=NEW,
                share_class_figi=NEW,
                cik="2",
                active=True,
                asset_type="CS",
            )
        ],
        schema=SECURITIES_SCHEMA,
    )


def interval(**kwargs):
    return dict(
        dict(
            symbol="ABC",
            security_id=NEW,
            start_basis="unknown",
            line="regular",
            asset_type="CS",
            basis="directory",
        ),
        **kwargs,
    )


def runs():
    return pl.DataFrame(
        [("ABC", A, B, C), ("ABC", C, D, None)],
        schema=["symbol", "first", "last", "following"],
        orient="row",
    )


def test_reuse_requires_one_historical_class_and_a_separate_later_holder():
    listing = dict(
        name="First Inc.", primary_exchange="XNYS", cik="1", share_class_figi=OLD, type="CS"
    )
    args = dict(first={"ABC": A}, observed=runs(), listings={"ABC": [(A, listing)]})
    spans = pl.DataFrame([interval()], schema=ATTRIBUTES_SCHEMA)
    current = security()
    result = history.reconcile(current, spans, **args)
    assert result[1].select("security_id", "start_date", "end_date").rows() == [
        (OLD, A, B),
        (NEW, C, None),
    ]
    assert result[0]["delist_date"].null_count() == 2
    assert all(x.equals(y) for x, y in zip(result, history.reconcile(*result, **args), strict=True))
    args["listings"]["ABC"].append((B, dict(listing, cik="2", share_class_figi=NEW)))
    assert history.reconcile(current, spans, **args)[1].equals(spans)


def test_a_reused_tickers_former_holder_stays_apart_when_the_later_one_ends_too():
    listing = dict(
        name="First Inc.", primary_exchange="XNYS", cik="1", share_class_figi=OLD, type="CS"
    )
    ended = security().with_columns(active=pl.lit(False), delist_date=pl.lit(D))
    spans = pl.DataFrame([interval(end_date=D)], schema=ATTRIBUTES_SCHEMA)
    args = dict(first={"ABC": A}, observed=runs(), listings={"ABC": [(A, listing)]})
    result = history.reconcile(ended, spans, **args)
    assert result[1].select("security_id", "start_date", "end_date").rows() == [
        (OLD, A, B),
        (NEW, C, D),
    ]
    assert all(x.equals(y) for x, y in zip(result, history.reconcile(*result, **args), strict=True))


@pytest.mark.parametrize("overlap", [True, False])
def test_when_issued_requires_a_continuous_regular_line_through_the_handover(overlap):
    temp = interval(
        symbol="ABCV",
        start_date=date(2024, 12, 16),
        end_date=date(2025, 1, 1),
        name="ABC When-Issued",
    )
    regular = interval(start_date=C, start_basis="stated")
    spans = pl.DataFrame([temp, regular], schema=ATTRIBUTES_SCHEMA)
    obs = runs()
    if overlap:
        obs = obs.tail(1).with_columns(first=pl.lit(date(2024, 1, 2)))
    _, result = history.reconcile(security(), spans, first={"ABC": A}, observed=obs, listings={})
    assert result["start_date"][0] == (date(2024, 1, 2) if overlap else C)
    assert result["line"][1] == ("when_issued" if overlap else "regular")


def test_partnerre_and_prenetics_do_not_share_a_predecessor_or_a_cash_payment():
    from usequity.datasets.corporate_actions import settlements
    from usequity.datasets.corporate_actions.source import SCHEMA

    pre = security().with_columns(
        symbol=pl.lit("PRE"),
        cik=pl.lit("0001876431"),
        security_id=pl.lit("BBG0131XQ4L8"),
        share_class_figi=pl.lit("BBG0131XQ4L8"),
    )
    spans = pl.DataFrame(
        [interval(symbol="PRE", security_id="BBG0131XQ4L8")], schema=ATTRIBUTES_SCHEMA
    )
    boundary = date(2022, 5, 18)
    evidence = pl.DataFrame(
        [("PRE", A, date(2016, 3, 17), boundary), ("PRE", boundary, D, None)],
        schema=["symbol", "first", "last", "following"],
        orient="row",
    )
    listing = dict(cik="0000911421", name="PartnerRe Ltd", primary_exchange="XNYS")
    _, repaired = history.reconcile(
        pre,
        spans,
        first={"PRE": A},
        observed=evidence,
        listings={"PRE": [(date(2016, 1, 20), listing)]},
    )
    assert repaired["start_date"].to_list() == [A, boundary]
    assert repaired["security_id"].n_unique() == 2
    blank = pl.DataFrame(schema=SCHEMA)
    assert settlements.supplement(blank, spans).is_empty()
    assert settlements.supplement(blank, repaired).select(
        "ex_date", "action_type", "cash"
    ).rows() == [(date(2016, 3, 18), "cash_merger", 140.5)]
    div = pl.DataFrame(
        [dict(symbol="PRE", action_type="cash_dividend", cash=3.0, ex_date=date(2016, 3, 18))],
        schema=SCHEMA,
    )
    with pytest.raises(ValueError, match="dividend"):
        settlements.supplement(div, repaired)
