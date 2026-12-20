"""The correction rules: splits placed where the closes show them, inferred, and bad prints."""

from __future__ import annotations

from datetime import date, timedelta

import polars as pl
import pytest

from usequity.datasets.adj_factors import derive, infer, needed_sessions
from usequity.datasets.corporate_actions.source import SCHEMA
from usequity.datasets.returns import derive as returns

HISTORY_SCHEMA = {
    "symbol": pl.String,
    "start_date": pl.Date,
    "end_date": pl.Date,
    "security_id": pl.String,
    "name": pl.String,
}
NO_EVENTS = pl.DataFrame(
    schema={
        "security_id": pl.String,
        "event_date": pl.Date,
        "event_type": pl.String,
        "symbol": pl.String,
        "last_trade": pl.Date,
        "reason": pl.String,
        "cik": pl.String,
    }
)
NO_ACTIONS = pl.DataFrame(
    schema={
        "ex_date": pl.Date,
        "symbol": pl.String,
        "action_type": pl.String,
        "seq": pl.Int32,
        "cash": pl.Float64,
        "new_symbol": pl.String,
        "new_shares": pl.Float64,
    }
)
NO_FILINGS = pl.DataFrame(schema={"cik": pl.String, "form": pl.String, "filed": pl.Date})


def _history(rows: list[tuple]) -> pl.DataFrame:
    """(symbol, start, end, security, name) rows."""
    return pl.DataFrame(rows, schema=HISTORY_SCHEMA, orient="row")


def _split(ex: date, symbol: str, ratio: float, source: str = "alpaca") -> pl.DataFrame:
    """One reverse split of *ratio* to 1; an Alpaca one has no Massive match."""
    row = {
        "ex_date": ex,
        "symbol": symbol,
        "action_type": "reverse_split",
        "seq": 0,
        "split_from": ratio,
        "split_to": 1.0,
        "kind": "reverse_split",
        "source": source,
        "cross_check": "alpaca_only" if source == "alpaca" else "both",
    }
    frame = pl.DataFrame([row])
    return frame.select(
        [
            pl.col(c).cast(t) if c in frame.columns else pl.lit(None, t).alias(c)
            for c, t in SCHEMA.items()
        ]
    )


def _days(start: date, count: int) -> list[date]:
    """*count* weekdays from *start*."""
    days, day = [], start
    while len(days) < count:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    return days


def _bars(symbol: str, days: list[date], closes: list[float], volumes=None) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "symbol": symbol,
            "trade_date": days,
            "close": closes,
            "volume": volumes if volumes is not None else [1000.0] * len(days),
        }
    )


def _factor_rows(factors: pl.DataFrame) -> list[tuple]:
    return factors.select("ex_date", "symbol", "share_factor", "flags").rows()


def test_a_split_under_the_old_ticker_on_the_new_ones_first_day_counts_under_the_new():
    # Alpaca put FBRX's 1:15 under TOCA, the ticker that ended the day before.
    days = _days(date(2020, 6, 11), 4)
    history = _history(
        [
            ("TOCA", None, days[2], "S", None),
            ("FBRX", days[3], None, "S", None),
        ]
    )
    bars = pl.concat([_bars("TOCA", days[:3], [1.26, 1.31, 1.26]), _bars("FBRX", days[3:], [16.8])])
    factors = derive(_split(days[3], "TOCA", 15.0), bars, history)
    assert _factor_rows(factors) == [(days[3], "FBRX", 15.0, [])]


def test_the_split_follows_the_old_holder_when_the_ticker_passes_on_that_day():
    # FIXX became QTTB on the ex-date, and another security took FIXX the same day.
    days = _days(date(2024, 3, 21), 4)
    history = _history(
        [
            ("FIXX", None, days[2], "S", None),
            ("QTTB", days[3], None, "S", None),
            ("FIXX", days[3], None, "OTHER", None),
        ]
    )
    bars = pl.concat(
        [_bars("FIXX", days[:3], [0.88, 0.93, 0.93]), _bars("QTTB", days[3:], [16.66])]
    )
    factors = derive(_split(days[3], "FIXX", 18.0), bars, history)
    assert _factor_rows(factors) == [(days[3], "QTTB", 18.0, [])]


def test_a_split_the_closes_show_a_few_sessions_late_counts_there_and_is_flagged():
    days = _days(date(2025, 6, 9), 7)
    # The vendor repeats the old close until the stock trades again after its 1:100.
    closes = [0.0949, 0.0949, 0.0949, 0.0949, 0.0949, 10.15, 8.3]
    volumes = [500.0, 0.0, 0.0, 0.0, 0.0, 97547.0, 24113.0]
    bars = _bars("AIM", days, closes, volumes)
    history = _history([("AIM", None, None, "S", None)])
    split = _split(days[1], "AIM", 100.0)
    factors = derive(split, bars, history)
    assert _factor_rows(factors) == [(days[5], "AIM", 100.0, ["split_redated"])]
    # Past the window it is too far to be the same split, and Alpaca's alone is dropped.
    assert derive(_split(days[1] - timedelta(days=20), "AIM", 100.0), bars, history).is_empty()
    # Derivation from only the sessions it reads gives the same.
    kept = needed_sessions(split, bars.select("symbol", "trade_date"), history)
    trimmed = bars.join(kept, on=["symbol", "trade_date"], how="semi")
    assert trimmed.height < bars.height or kept.height == bars.height
    assert derive(split, trimmed, history).equals(factors)


def test_a_massive_split_the_first_bar_contradicts_is_flagged_beside_alpacas_that_it_shows():
    # SESN to CARM: no bar on the ex-date; the next shows Alpaca's 1:20, not Massive's 2:1.
    days = _days(date(2023, 3, 6), 4)
    history = _history(
        [
            ("SESN", None, days[2] - timedelta(days=1), "S", None),
            ("CARM", days[3], None, "S", None),
        ]
    )
    bars = pl.concat([_bars("SESN", days[:2], [0.5861, 0.6288]), _bars("CARM", days[3:], [3.61])])
    massive = _split(days[2], "SESN", 0.5, "massive")
    factors = derive(pl.concat([_split(days[2], "SESN", 20.0), massive]), bars, history)
    assert _factor_rows(factors) == [(days[3], "CARM", 20.0, ["split_not_in_prices"])]


def _jump_bars(symbol: str, before: float, after: float, volume_after: float) -> pl.DataFrame:
    """Thirty sessions at *before* on 1,000,000 shares, then thirty at *after*."""
    days = _days(date(2019, 3, 1), 60)
    closes = [before] * 30 + [after] * 30
    volumes = [1_000_000.0] * 30 + [volume_after] * 30
    return _bars(symbol, days, closes, volumes)


TYPES = pl.DataFrame(
    {
        "security_id": ["S", "W"],
        "asset_type": ["CS", "WARRANT"],
        "cik": ["0000000001", "0000000001"],
    }
)


def _charter(filed: date) -> pl.DataFrame:
    return pl.DataFrame({"cik": ["0000000001"], "filed": [filed], "items": ["5.03,9.01"]})


def _inferred(bars: pl.DataFrame, filings: pl.DataFrame, security: str = "S") -> list[tuple]:
    history = _history([(bars["symbol"][0], None, None, security, None)])
    found = infer.jumps(bars, history)
    no_actions = _split(date(2019, 1, 2), "NONE", 2.0).head(0)
    factors = derive(no_actions, bars, history, jumps=found, filings=filings, types=TYPES)
    return _factor_rows(factors)


def test_a_reverse_split_no_source_records_is_inferred_with_a_charter_amendment():
    bars = _jump_bars("TST", 0.70, 7.115, 80_000.0)
    jumped = bars["trade_date"][30]
    filings = _charter(jumped - timedelta(days=10))
    assert _inferred(bars, filings) == [(jumped, "TST", 10.0, ["split_inferred"])]
    # Without the 8-K the session is only marked.
    assert _inferred(bars, filings.head(0)) == [
        (jumped, "TST", 1.0, ["suspected_unrecorded_split"])
    ]
    # An 8-K too far off does not count.
    far = _charter(jumped - timedelta(days=infer.FILED_DAYS + 1))
    assert _inferred(bars, far)[0][3] == ["suspected_unrecorded_split"]


def test_a_jump_on_rising_volume_or_of_a_warrant_or_that_falls_back_is_not_a_split():
    filings = _charter(date(2019, 4, 1))
    # A pump trades more after the jump, not less.
    assert _inferred(_jump_bars("PUMP", 1.0, 12.0, 30_000_000.0), filings) == []
    # A warrant's price moves tenfold on its own.
    assert _inferred(_jump_bars("ABCW", 0.05, 0.6, 50_000.0), filings, security="W") == []
    # A print the next session takes back is no split.
    bars = _jump_bars("BACK", 1.0, 12.0, 50_000.0)
    bars = bars.with_columns(
        pl.when(pl.int_range(pl.len()) > 30).then(1.05).otherwise(pl.col("close")).alias("close")
    )
    assert _inferred(bars, filings) == []


def test_the_nearest_usual_ratio_is_chosen_on_a_log_scale():
    frame = pl.DataFrame({"jump": [10.2, 13.3, 13.9, 17.8, 31.4, 1500.0]})
    found = frame.select(infer.nearest_ratio(pl.col("jump")).alias("ratio"))["ratio"].to_list()
    assert found == [10.0, 12.0, 15.0, 20.0, 30.0, 1000.0]


def _returns(bars: pl.DataFrame, factors: pl.DataFrame, history: pl.DataFrame) -> pl.DataFrame:
    types = pl.DataFrame({"security_id": ["S"], "asset_type": ["CS"]})
    return returns(bars, factors, history, NO_EVENTS, NO_ACTIONS, NO_FILINGS, types)


FACTORS = {
    "ex_date": pl.Date,
    "symbol": pl.String,
    "price_factor": pl.Float64,
    "share_factor": pl.Float64,
    "dividend_factor": pl.Float64,
    "flags": pl.List(pl.String),
}


def test_a_print_the_next_bar_takes_back_empties_both_returns():
    days = _days(date(2022, 11, 1), 5)
    bars = _bars("ABCW", days, [0.0009, 0.0009, 0.01, 0.0009, 0.0010])
    history = _history([("ABCW", None, None, "S", None)])
    found = _returns(bars, pl.DataFrame(schema=FACTORS), history)
    assert found["retx"].to_list()[2:4] == [None, None]
    assert found["flags"].to_list() == [
        [],
        [],
        ["suspected_bad_print"],
        ["suspected_bad_print"],
        [],
    ]
    assert found["retx"][4] == pytest.approx(0.0010 / 0.0009 - 1)
    # A jump that stays is no bad print.
    stays = bars.with_columns(pl.Series("close", [0.0009, 0.0009, 0.01, 0.0098, 0.0101]))
    assert _returns(stays, pl.DataFrame(schema=FACTORS), history)["flags"].list.len().sum() == 0


def test_an_inferred_split_empties_its_days_return_and_a_marked_one_only_flags_it():
    days = _days(date(2019, 4, 24), 4)
    bars = _bars("TST", days, [0.70, 0.71, 7.115, 7.2])
    history = _history([("TST", None, None, "S", None)])
    inferred = pl.DataFrame(
        [(days[2], "TST", 10.0, 10.0, 1.0, ["split_inferred"])], schema=FACTORS, orient="row"
    )
    found = _returns(bars, inferred, history)
    assert found.row(2, named=True)["ret"] is None
    assert found["flags"][2].to_list() == ["split_inferred"]
    assert found["retx"][3] == pytest.approx(7.2 / 7.115 - 1)
    marked = pl.DataFrame(
        [(days[2], "TST", 1.0, 1.0, 1.0, ["suspected_unrecorded_split"])],
        schema=FACTORS,
        orient="row",
    )
    found = _returns(bars, marked, history)
    assert found["retx"][2] == pytest.approx(7.115 / 0.71 - 1)
    assert found["flags"][2].to_list() == ["suspected_unrecorded_split"]


def test_a_jump_beside_a_change_of_name_is_marked_a_suspected_reverse_merger():
    days = _days(date(2025, 3, 3), 4)
    history = _history(
        [
            ("KNW", None, days[1], "S", "Know Labs"),
            ("KNW", days[2], None, "S", "USBC"),
        ]
    )
    bars = _bars("KNW", days, [0.30, 0.31, 10.8, 10.5])
    found = _returns(bars, pl.DataFrame(schema=FACTORS), history)
    assert found["flags"].to_list() == [[], [], ["suspected_reverse_merger"], []]
    assert found["retx"][2] == pytest.approx(10.8 / 0.31 - 1)
    # The same jump with no change of name is left alone.
    plain = _history([("KNW", None, None, "S", "Know Labs")])
    assert _returns(bars, pl.DataFrame(schema=FACTORS), plain)["flags"].list.len().sum() == 0
