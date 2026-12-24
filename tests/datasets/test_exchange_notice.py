"""The ex-date cash unit and split both survive a ticker change."""

from datetime import date

import polars as pl
import pytest

from usequity.datasets.adj_factors.derive import derive
from usequity.datasets.corporate_actions import merge, notices, number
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
    assert _compatible_sources("corporate_actions", "massive", {"massive", "alpaca", "nasdaq"})
    assert not _compatible_sources("corporate_actions", "massive", {"massive", "watchlist"})
    assert not _compatible_sources("daily_bars", "alpaca", {"nasdaq", "alpaca"})
