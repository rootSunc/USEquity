"""The ex-date cash unit and split both survive a ticker change."""

from datetime import date

import polars as pl
import pytest

from usequity.datasets.adj_factors.derive import derive
from usequity.datasets.corporate_actions import merge, notices, number, spinoffs
from usequity.steps.run import _compatible_sources

FRI = date(2026, 11, 20)
MON = date(2026, 11, 23)
TUE = date(2026, 11, 24)


def history(successor="one"):
    return pl.DataFrame(
        dict(
            symbol=["RLYB", "AVZO"],
            security_id=["one", successor],
            start_date=[date(2021, 7, 29), MON],
            end_date=[date(2026, 11, 22), None],
        )
    )


def vendor():
    return number(
        pl.DataFrame(
            [
                dict(
                    ex_date=MON,
                    symbol="RLYB",
                    action_type="reverse_split",
                    kind="reverse_split",
                    split_from=2.0,
                    split_to=1.0,
                    source="alpaca",
                )
            ]
        )
    )


def test_combined_distribution_and_split_on_rename():
    h = history()
    raw = vendor()
    bars = pl.DataFrame(
        dict(trade_date=[FRI, MON, TUE], symbol=["RLYB", "AVZO", "AVZO"], close=[15.47, 4.19, 5.1])
    )
    actions = notices.supplement(raw, h)
    assert actions.height == 2
    assert actions.filter(pl.col("source") == "alpaca").equals(raw)
    assert actions.filter(pl.col("source") == "nasdaq").select(
        "symbol", "cash", "currency"
    ).rows() == [("AVZO", 27.8, "USD")]
    assert notices.supplement(actions, h).equals(actions)
    assert notices.supplement(raw, history("other")).equals(raw)
    assert not notices.confirmed(actions, history("other"))
    assert derive(actions, bars.head(1), h).is_empty()
    assert derive(raw, bars, h).is_empty()
    for fresh in (
        actions,
        notices.supplement(raw.clear(), h),
        merge(actions, actions.clear(), TUE),
        merge(actions, actions, MON),
    ):
        factor = derive(fresh, bars, h)
        assert factor.height == 1
        day, ticker, price, share, dividend, flags = factor.row(0)
        assert (day, ticker, price, share, flags) == (MON, "AVZO", 2.0, 2.0, [])
        assert dividend == pytest.approx(1 - 13.90 / 15.47)
        assert 4.19 / (15.47 * price) - dividend == pytest.approx((4.19 / 2 + 13.90) / 15.47 - 1)
        assert 4.19 / (15.47 * share) - 1 == pytest.approx(4.19 / (2 * 15.47) - 1)


@pytest.mark.parametrize("cash", [13.90, 27.80])
def test_notice_does_not_stack_with_a_later_vendor_payment(cash):
    h = history()
    combined = notices.supplement(vendor(), h)
    corrected = combined.with_columns(
        pl.when(pl.col("cash").is_not_null())
        .then(pl.lit("massive"))
        .otherwise(pl.col("source"))
        .alias("source"),
        pl.col("cash").fill_null(0).replace(27.80, cash).replace(0, None),
    )
    assert notices.supplement(corrected, h).equals(combined)
    with pytest.raises(ValueError, match="distribution"):
        notices.supplement(combined.with_columns(pl.col("cash") * 3), h)
    with pytest.raises(ValueError, match="split"):
        notices.supplement(combined.with_columns(pl.col("split_from") * 3), h)


def test_exchange_supplement_does_not_authorize_vendor_switch():
    assert _compatible_sources(
        "corporate_actions", "massive", {"massive", "alpaca", "nasdaq", "sec"}
    )
    assert not _compatible_sources("corporate_actions", "massive", {"massive", "watchlist"})
    assert not _compatible_sources("daily_bars", "alpaca", {"nasdaq", "alpaca"})


@pytest.mark.parametrize(
    ("symbol", "day", "previous", "close", "children", "combined"),
    [
        (
            "RRD",
            date(2016, 10, 3),
            15.72,
            23.81,
            {"DFIN": 22.97, "LKSD": 28.61},
            23.81 + (22.97 + 28.61) * 3 / 8,
        ),
        (
            "HLT",
            date(2017, 1, 4),
            27.39,
            58.0,
            {"PK": 29.90, "HGV": 25.85},
            58.0 + 29.90 * 0.6 + 25.85 * 0.3,
        ),
    ],
)
def test_distributions_before_consolidation_are_valued_per_surviving_share(
    symbol, day, previous, close, children, combined
):
    from datetime import timedelta

    event = vendor().with_columns(
        symbol=pl.lit(symbol), ex_date=pl.lit(day), source=pl.lit("massive"), split_from=pl.lit(3.0)
    )
    bars = pl.DataFrame(
        {
            "trade_date": [day - timedelta(days=1), day, day, day],
            "symbol": [symbol, symbol, *children],
            "close": [previous, close, *children.values()],
        }
    )
    held = pl.DataFrame(
        dict(symbol=[symbol], security_id=["one"], start_date=[None], end_date=[None]),
        schema=history().schema,
    )
    assert spinoffs.supplement(event, history()).equals(event)
    assert spinoffs.supplement(event.with_columns(split_from=2.0), held).height == 1
    updated = spinoffs.supplement(event, held)
    assert updated.height == 3
    assert spinoffs.supplement(updated, held).equals(updated)
    factor = derive(updated, bars)
    assert factor.height == 1 and factor["share_factor"][0] == 3
    assert close / (previous * factor["price_factor"][0]) == pytest.approx(
        combined / (previous * 3)
    )
    assert factor["flags"][0].to_list() == []
    wrong = pl.when(pl.col("action_type") == "spin_off").then(9.0)
    vendor_terms = updated.with_columns(new_shares=wrong)
    assert spinoffs.supplement(vendor_terms, held).equals(updated)


def test_cscif_uses_net_ratio_without_rewriting_source_reports():
    event = vendor().with_columns(
        symbol=pl.lit("CSCIF"),
        ex_date=pl.lit(date(2026, 7, 7)),
        source=pl.lit("massive"),
        split_from=pl.lit(150.0),
    )
    bars = pl.DataFrame(
        {
            "trade_date": [date(2026, 7, 6), date(2026, 7, 7)],
            "symbol": ["CSCIF"] * 2,
            "close": [1.0, 3.1],
        }
    )
    assert derive(event, bars)["share_factor"].to_list() == [3.0]
    assert event["split_from"].to_list() == [150.0]


def test_same_split_published_under_both_names_is_counted_once_per_source():
    from usequity.datasets.corporate_actions.source import SCHEMA
    from usequity.steps.actions import reconcile

    day = date(2020, 1, 6)
    events = pl.DataFrame(
        [
            dict(
                ex_date=day,
                symbol=sym,
                source=source,
                action_type="reverse_split",
                seq=0,
                split_from=8.0,
                split_to=1.0,
                kind="reverse_split",
            )
            for sym, source in [("VANI", "massive"), ("EYES", "massive"), ("EYES", "alpaca")]
        ],
        schema=SCHEMA,
    )
    h = pl.DataFrame(
        dict(
            symbol=["EYES"],
            security_id=["BBG002ZQP3J5"],
            start_date=[date(2016, 1, 4)],
            end_date=[date(2022, 8, 30)],
        )
    )

    class Empty:
        def revisions(self, name):
            return []

    result = reconcile(Empty(), events, h)
    assert result["symbol"].to_list() == ["EYES", "EYES"]
    assert result["cross_check"].to_list() == ["both", "both"]
    assert reconcile(Empty(), result, h).equals(result)
    assert notices.share_owners(events, h.with_columns(security_id=pl.lit("other"))).equals(events)


def test_blank_merger_recipient_requires_multiple_coherent_settlements():
    from usequity.datasets.corporate_actions import settlements
    from usequity.datasets.corporate_actions.source import SCHEMA

    event = pl.DataFrame(
        [
            dict(
                symbol="OUT",
                ex_date=FRI,
                seq=0,
                action_type="stock_merger",
                source="alpaca",
                new_shares=1.0,
            )
        ],
        schema=SCHEMA,
    )
    spans = history("two").with_columns(
        symbol=pl.Series(["OUT", "IN"]),
        line=pl.lit("regular"),
        status=pl.Series(["delisted", "listed"]),
        start_date=pl.lit(FRI),
    )
    reports = event.select("symbol", "ex_date", "new_shares", "cash").with_columns(
        cusip=pl.lit("001234567")
    )
    fails = pl.DataFrame(
        dict(cusip=["001234567"] * 2, symbol=["IN", "IN"], settlement_date=[MON, TUE])
    )
    assert settlements.recipients(event, spans, reports, fails)["new_symbol"].item() == "IN"
    assert settlements.recipients(event, spans, reports, fails.head(1)).equals(event)
    assert settlements.recipients(event, spans, reports, pl.concat([fails.head(1)] * 2)).equals(
        event
    )
    assert settlements.recipients(
        event, spans.with_columns(security_id=pl.lit("one")), reports, fails
    ).equals(event)


def test_the_new_recipient_can_start_trading_on_the_next_session():
    from usequity.datasets.corporate_actions import settlements
    from usequity.datasets.corporate_actions.source import SCHEMA

    event = pl.DataFrame(
        [
            dict(
                symbol="OUT",
                ex_date=FRI,
                seq=0,
                action_type="stock_merger",
                source="alpaca",
                new_shares=1.29,
            )
        ],
        schema=SCHEMA,
    )
    spans = history("two").with_columns(
        symbol=pl.Series(["OUT", "IN"]),
        line=pl.lit("regular"),
        status=pl.Series(["delisted", "listed"]),
    )
    reports = event.select("symbol", "ex_date", "new_shares", "cash").with_columns(
        cusip=pl.lit("001234567")
    )
    fails = pl.DataFrame(
        dict(cusip=["001234567"] * 2, symbol=["IN", "IN"], settlement_date=[MON, TUE])
    )
    assert settlements.recipients(event, spans, reports, fails)["new_symbol"].item() == "IN"
    additional = spans.head(1).with_columns(symbol=pl.lit("IN"), security_id=pl.lit("prior"))
    assert settlements.recipients(event, pl.concat([spans, additional]), reports, fails).equals(
        event
    )
