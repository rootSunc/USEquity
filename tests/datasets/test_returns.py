"""Daily returns from bars and factors, and delisting returns on last bars."""

from __future__ import annotations

from datetime import date, timedelta

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError

from usequity import REGISTRY, USLake
from usequity.datasets.returns import derive
from usequity.health import Report
from usequity.steps.returns import rederive

D = [date(2024, 3, day) for day in (1, 4, 5, 6, 7)]
HISTORY = pl.DataFrame(
    {
        "symbol": ["OLD", "NEW", "T", "ACQ", "F", "B"],
        "start_date": [None, D[2], None, None, None, None],
        "end_date": [D[1], None, None, None, None, None],
        "security_id": ["S1", "S1", "ST", "SA", "SF", "SB"],
        "line": [None] * 6,
    },
    schema_overrides={"start_date": pl.Date, "end_date": pl.Date},
)
FACTORS_SCHEMA = {
    "ex_date": pl.Date,
    "symbol": pl.String,
    "price_factor": pl.Float64,
    "share_factor": pl.Float64,
    "dividend_factor": pl.Float64,
    "flags": pl.List(pl.String),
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
TYPES = pl.DataFrame(
    {"security_id": ["S1", "ST", "SA", "SF", "SB"], "asset_type": ["CS", "CS", "CS", "ETF", "CS"]}
)


def _bars(rows: list[tuple]) -> pl.DataFrame:
    return pl.DataFrame(rows, schema=["symbol", "trade_date", "close"], orient="row")


def _factors(rows: list[tuple]) -> pl.DataFrame:
    return pl.DataFrame([(*row, []) for row in rows], schema=FACTORS_SCHEMA, orient="row")


def test_a_return_runs_through_a_rename_and_counts_dividends_and_splits():
    bars = _bars(
        [
            ("OLD", D[0], 100.0),
            ("OLD", D[1], 102.0),
            ("NEW", D[2], 51.5),  # 2-for-1 on the first day under the new ticker
            ("NEW", D[3], 50.0),  # a 1.0 dividend went ex
            ("NEW", D[4], 45.0),  # a spin-off kept 90% of the value
        ]
    )
    factors = _factors(
        [
            (D[2], "NEW", 0.5, 0.5, 1.0),
            (D[3], "NEW", 1.0, 1.0, (51.5 - 1.0) / 51.5),
            (D[4], "NEW", 0.9, 1.0, 1.0),
        ]
    )
    found = derive(bars, factors, HISTORY, NO_EVENTS, NO_ACTIONS, TYPES)
    assert found["prev_date"].to_list() == [None, D[0], D[1], D[2], D[3]]
    assert found["ret"].to_list() == pytest.approx(
        [None, 0.02, 51.5 * 2 / 102 - 1, (50 + 1) / 51.5 - 1, 45 / (50 * 0.9) - 1],
        nan_ok=True,
    )
    # The spin-off's value is a distribution: in ret, not in retx.
    assert found["retx"].to_list()[2:] == pytest.approx(
        [51.5 * 2 / 102 - 1, 50 / 51.5 - 1, 45 / 50 - 1]
    )
    assert found["delisting_return"].is_null().all()


def _gone(rows: list[tuple]) -> pl.DataFrame:
    """Delisting events: (security_id, symbol, last_trade, reason)."""
    return pl.DataFrame(
        [
            (sid, D[4], "delisting", sym, last, reason, f"cik-{sid}")
            for sid, sym, last, reason in rows
        ],
        schema=NO_EVENTS.schema,
        orient="row",
    )


def _actions(rows: list[tuple]) -> pl.DataFrame:
    """(ex_date, symbol, action, cash, new_symbol, new_shares)."""
    return pl.DataFrame(
        [(ex, sym, act, 0, cash, new, shares) for ex, sym, act, cash, new, shares in rows],
        schema=NO_ACTIONS.schema,
        orient="row",
    )


def test_delisting_returns_take_the_first_value_that_applies():
    bars = _bars(
        [
            ("T", D[0], 20.0),
            ("T", D[1], 20.0),
            ("ACQ", D[0], 50.0),
            ("ACQ", D[2], 44.0),
            ("F", D[1], 10.0),
            ("B", D[1], 2.0),
            ("NEW", D[1], 8.0),
        ]
    )
    history = HISTORY.with_columns(
        pl.when(pl.col("symbol") == "NEW")
        .then(None)
        .otherwise(pl.col("start_date"))
        .alias("start_date"),
        pl.when(pl.col("symbol") == "OLD")
        .then(D[0])
        .otherwise(pl.col("end_date"))
        .alias("end_date"),
    ).filter(pl.col("symbol") != "OLD")
    events = _gone(
        [
            ("ST", "T", D[1], "merger"),
            ("SF", "F", D[1], "exchange_removal"),
            ("SB", "B", D[1], "bankruptcy"),
            ("S1", "NEW", D[1], "merger"),
        ]
    )
    actions = _actions([(D[2], "T", "stock_merger", 1.0, "ACQ", 0.5)])
    found = derive(bars, _factors([]), history, events, actions, TYPES).filter(
        pl.col("delisting_basis").is_not_null() | (pl.col("flags").list.len() > 0)
    )
    assert found.select("symbol", "delisting_basis", "delisting_return", "flags").sort(
        "symbol"
    ).rows() == [
        ("B", None, None, ["delisting_return_missing"]),
        ("F", "last_close", 0.0, ["delisting_return_estimated"]),
        ("NEW", "last_close", 0.0, ["delisting_return_estimated"]),
        ("T", "stock_merger", pytest.approx((0.5 * 44 + 1) / 20 - 1), []),
    ]
    # The acquirer is listed abroad: no price for the shares, so the last close.
    abroad = _actions([(D[2], "T", "stock_merger", None, "XYZF", 0.5)])
    again = derive(bars, _factors([]), history, events, abroad, TYPES)
    assert again.filter(pl.col("symbol") == "T", pl.col("trade_date") == D[1]).select(
        "delisting_basis", "delisting_return", "flags"
    ).rows() == [("last_close", 0.0, ["delisting_return_estimated"])]
    # A cash merger, and a worthless removal behind it, of the same ticker.
    cash = _actions(
        [(D[3], "T", "worthless", None, None, None), (D[2], "T", "cash_merger", 21.0, None, None)]
    )
    paid = derive(bars, _factors([]), history, events, cash, TYPES)
    assert paid.filter(pl.col("symbol") == "T", pl.col("trade_date") == D[1]).select(
        "delisting_basis", "delisting_return"
    ).rows() == [("cash_merger", pytest.approx(0.05))]


@pytest.fixture
def lake(tmp_path):
    try:
        return USLake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))


def test_the_step_writes_returns_once_per_change_of_its_inputs(lake):
    with lake.write("seed") as write:
        write.replace(
            "security_attributes",
            pl.DataFrame(
                {
                    "symbol": ["B"],
                    "start_date": [None],
                    "end_date": [D[1]],
                    "security_id": ["SB"],
                    "basis": ["stated"],
                    "start_basis": ["unknown"],
                    "status": ["delisted"],
                    "line": ["regular"],
                },
                schema_overrides={"start_date": pl.Date},
            ),
        )
        write.put("daily_bars", _bars([("B", D[0], 2.0), ("B", D[1], 1.0)]))
        write.put("security_events", _gone([("SB", "B", D[1], "bankruptcy")]))
        write.commit()
    report = Report()
    rederive(lake, report)
    assert len(report.commits) == 1
    stored = lake.load("returns").sort("trade_date")
    assert stored.select("trade_date", "ret", "flags").rows() == [
        (D[0], None, []),
        (D[1], -0.5, ["delisting_return_missing"]),
    ]
    rederive(lake, report)
    assert len(report.commits) == 1


def test_a_new_rule_version_or_a_new_input_revision_derives_again(lake, monkeypatch):
    from dataclasses import replace

    from usequity.steps import derivations

    test_the_step_writes_returns_once_per_change_of_its_inputs(lake)
    assert not derivations.due(lake, "returns")
    raised = replace(derivations.DERIVATIONS["returns"], version=99)
    monkeypatch.setitem(derivations.DERIVATIONS, "returns", raised)
    assert derivations.due(lake, "returns")
    report = Report()
    rederive(lake, report)
    assert not derivations.due(lake, "returns")
    with lake.write("later") as write:
        write.put("daily_bars", _bars([("B", D[2], 1.0)]))
        write.commit()
    assert derivations.due(lake, "returns")


def test_a_return_after_a_long_run_without_trades_is_empty_and_flagged():
    from datetime import timedelta

    from usequity.datasets.returns.derive import STALE_BARS

    days = [date(2020, 1, 1) + timedelta(days=i) for i in range(STALE_BARS + 3)]
    # A trade, STALE_BARS repeats of its price with no volume, then a new listing at 30.
    closes = [0.5] * (STALE_BARS + 1) + [30.0, 31.0]
    volumes = [100.0] + [0.0] * STALE_BARS + [500.0, 400.0]
    bars = pl.DataFrame({"symbol": "T", "trade_date": days, "close": closes, "volume": volumes})
    found = derive(bars, _factors([]), HISTORY, NO_EVENTS, NO_ACTIONS, TYPES)
    jump, after = found.row(-2, named=True), found.row(-1, named=True)
    assert (jump["ret"], jump["retx"], jump["prev_date"]) == (None, None, days[-3])
    assert jump["flags"] == ["stale_prev"]
    assert after["ret"] == pytest.approx(31 / 30 - 1) and after["flags"] == []
    # One bar fewer without a trade keeps the return.
    short = derive(
        bars.filter(pl.col("trade_date") != days[1]),
        _factors([]),
        HISTORY,
        NO_EVENTS,
        NO_ACTIONS,
        TYPES,
    )
    assert short.row(-2, named=True)["ret"] == pytest.approx(59.0)


def test_terminal_counts_exclude_nonterminal_flags_and_split_estimates():
    from usequity.steps.returns import coverage

    counts = coverage(
        pl.DataFrame(
            {
                "flags": [
                    [],
                    ["stale_prev"],
                    ["suspected_bad_print"],
                    ["delisting_return_estimated"],
                    ["delisting_return_missing", "stale_prev"],
                    [],
                ],
                "delisting_basis": [None, None, None, "last_close", None, "worthless"],
                "delisting_return": [None, None, None, 0.0, None, -1.0],
            }
        )
    )
    assert counts["last_bars"] == 3 and counts["with_return"] == 2
    assert counts["estimated"] == counts["unestimated"] == counts["missing"] == 1


@pytest.mark.parametrize("prior", [2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14])
def test_a_rebuild_runs_once_and_preserves_unaffected_returns(lake, monkeypatch, prior):
    from dataclasses import replace

    from usequity.steps import derivations

    rule = derivations.DERIVATIONS["returns"]
    assert rule.version == 15
    with monkeypatch.context() as old:
        old.setitem(derivations.DERIVATIONS, "returns", replace(rule, version=prior))
        test_the_step_writes_returns_once_per_change_of_its_inputs(lake)
    original = lake.snapshot()
    assert derivations.due(lake, "returns")
    report = Report()
    rederive(lake, report)
    rederive(lake, report)
    assert not derivations.due(lake, "returns")
    assert len(report.commits) == 1 and len(report.notes) == 1
    assert "1 terminal rows, 0 unestimated, 0 estimated, 1 missing" in report.notes[0]
    assert lake.load("returns").equals(lake.load("returns", snapshot=original))


@pytest.mark.parametrize("delay, stale", [(30, False), (31, True)])
def test_reverse_split_waiting_for_a_price_does_not_bridge_a_long_gap(delay, stale):
    from datetime import timedelta

    from usequity.datasets.returns import chain

    first = D[2] + timedelta(days=delay)
    bars = pl.DataFrame(
        {
            "symbol": ["OLD", "NEW", "NEW"],
            "trade_date": [D[1], first, first + timedelta(days=1)],
            "close": [1.0, 12.0, 13.2],
        }
    )
    factors = pl.DataFrame(
        [(D[2], "NEW", 10.0, 10.0, 1.0, [])], schema=FACTORS_SCHEMA, orient="row"
    )
    found = chain(bars, factors, HISTORY).sort("trade_date")
    assert found["prev_date"][1] == D[1]
    assert found["_flags"][1].to_list() == (["stale_prev"] if stale else [])
    for col in ("ret", "retx"):
        assert found[col][1] == (None if stale else pytest.approx(0.2))
        assert found[col][2] == pytest.approx(0.1)


def test_batches_preserve_complete_rename_and_acquirer_chains():
    from usequity.datasets.returns import batches

    bars = _bars(
        [
            ("OLD", D[1], 20.0),
            ("NEW", D[2], 11.0),
            ("T", D[1], 16.0),
            ("ACQ", D[2], 44.0),
            ("FREE", D[0], 3.0),
        ]
    )
    actions = _actions([(D[2], "T", "stock_merger", 1.0, "ACQ", 0.5)])
    args = (
        bars,
        _factors([(D[2], "NEW", 0.5, 0.5, 1.0)]),
        HISTORY,
        _gone([("ST", "T", D[1], "merger")]),
        actions,
        TYPES,
    )
    expected = derive(*args)
    assert batches.compute(*args, limit=1).equals(expected)
    assert expected.filter(pl.col("symbol") == "T")["delisting_return"].item() == pytest.approx(
        23 / 16 - 1
    )


@pytest.mark.parametrize(
    ("gap", "price", "stale"),
    [(30, 12.0, False), (31, 12.0, True), (179, 1.1, False), (180, 1.1, True)],
)
def test_gaps_without_a_single_frozen_bar(gap, price, stale):
    from datetime import timedelta

    bars = _bars([("T", D[0], 1.0), ("T", D[0] + timedelta(days=gap), price)])
    row = derive(bars, _factors([]), HISTORY, NO_EVENTS, NO_ACTIONS, TYPES).row(-1, named=True)
    assert ("stale_prev" in row["flags"]) == stale
    assert (row["retx"] is None) == stale


def test_cancellation_after_suspension_requires_the_actual_security_and_notice():
    from usequity.datasets.corporate_actions import settlements
    from usequity.datasets.corporate_actions.source import SCHEMA

    last = date(2023, 5, 2)
    sid = "BBG001S720V4"
    bars = _bars([("BBBY", last, 0.1)])
    history = HISTORY.head(1).with_columns(
        symbol=pl.lit("BBBY"), security_id=pl.lit(sid), end_date=pl.lit(last)
    )
    actions = settlements.supplement(pl.DataFrame(schema=SCHEMA), history)
    assert actions.height == 1 and settlements.supplement(actions, history).equals(actions)
    with pytest.raises(ValueError, match="Conflicting"):
        settlements.supplement(actions.with_columns(cash=pl.lit(1.0)), history)
    for owner, source, answer in [
        (sid, "sec", -1.0),
        ("REUSED", "sec", None),
        (sid, "alpaca", None),
    ]:
        events = _gone([(owner, "BBBY", last, "bankruptcy")]).with_columns(
            event_date=pl.lit(date(2023, 5, 3))
        )
        out = derive(
            bars,
            _factors([]),
            history.with_columns(security_id=pl.lit(owner)),
            events,
            actions.with_columns(source=pl.lit(source)),
            TYPES,
        )
        assert out["delisting_return"].item() == answer


@pytest.mark.parametrize("volume,expected", [(10, 1.29 * 7.65 / 10.05 - 1), (0, 0.0)])
def test_acquirer_price_skips_a_frozen_quote_from_a_previous_owner(volume, expected):
    bars = _bars([("T", D[1], 10.05), ("ACQ", D[1], 140.52), ("ACQ", D[2], 7.65)]).with_columns(
        volume=pl.Series([20, 0, volume])
    )
    events = _gone([("ST", "T", D[1], "merger")])
    actions = _actions([(D[1], "T", "stock_merger", None, "ACQ", 1.29)])
    row = (
        derive(bars, _factors([]), HISTORY, events, actions, TYPES)
        .filter(pl.col("symbol") == "T")
        .row(0, named=True)
    )
    assert row["delisting_return"] == pytest.approx(expected)
    # With no trade of the acquirer's own the last close stands in.
    assert row["delisting_basis"] == ("stock_merger" if volume else "last_close")


def test_an_exchange_into_the_same_ticker_is_priced_on_its_next_holders_first_bar():
    # NORW's holders got 0.47663 of the new NORW, which first traded the session after.
    bars = _bars([("T", D[0], 15.7), ("T", D[1], 15.4), ("T", D[2], 32.66)])
    history = pl.concat(
        [
            HISTORY.filter(pl.col("symbol") == "T").with_columns(end_date=pl.lit(D[1])),
            HISTORY.filter(pl.col("symbol") == "T").with_columns(
                security_id=pl.lit("SN"),
                start_date=pl.lit(D[2]),
                end_date=pl.lit(None, HISTORY.schema["end_date"]),
            ),
        ]
    )
    events = _gone([("ST", "T", D[1], "merger")])
    actions = _actions([(D[1], "T", "stock_merger", None, "T", 0.47663)])
    row = derive(bars, _factors([]), history, events, actions, TYPES).filter(
        pl.col("trade_date") == D[1]
    )
    assert row["delisting_basis"].item() == "stock_merger"
    assert row["delisting_return"].item() == pytest.approx(0.47663 * 32.66 / 15.4 - 1)


def test_a_separation_reported_as_a_merger_too_takes_the_last_close():
    # LAC split into LAAC and a new LAC; the source names LAAC alone, twice.
    bars = _bars([("T", D[0], 16.0), ("T", D[1], 16.19), ("ACQ", D[2], 6.01)])
    events = _gone([("ST", "T", D[1], "merger")])
    merger = (D[2], "T", "stock_merger", None, "ACQ", 1.0)
    actions = _actions([merger, (D[2], "T", "spin_off", None, "ACQ", 1.0)])
    row = (
        derive(bars, _factors([]), HISTORY, events, actions, TYPES)
        .filter(pl.col("symbol") == "T", pl.col("trade_date") == D[1])
        .select("delisting_basis", "delisting_return", "flags")
    )
    assert row.rows() == [("last_close", 0.0, ["delisting_return_estimated"])]


def test_incremental_write_keeps_flag_only_corrections_and_falls_back_on_deletion(lake):
    from usequity.steps.returns import changes

    bars = _bars([("T", D[0], 10.0), ("T", D[1], 11.0), ("T", D[2], 11.0)])
    rows = derive(bars, _factors([]), HISTORY, NO_EVENTS, NO_ACTIONS, TYPES)
    assert changes(lake, rows) is None
    with lake.write("seed") as write:
        assert write.put("returns", rows.head(2)) == 2
        write.commit()
    assert changes(lake, rows.head(2)).is_empty()
    revise = rows.with_columns(
        flags=pl.when(pl.col("trade_date") == D[1])
        .then(pl.lit(["delisting_return_missing"]))
        .otherwise(pl.col("flags"))
    )
    assert changes(lake, revise).equals(revise.tail(2))
    assert changes(lake, rows.tail(2)) is None
    assert (
        changes(lake, rows.with_columns(trade_date=pl.col("trade_date").dt.offset_by("1y"))) is None
    )


def test_receipts_identify_unique_exits_and_complete_terms():
    import re

    from usequity.datasets.corporate_actions.disclosures import RECEIPTS
    from usequity.datasets.corporate_actions.settlements import TERMINAL

    keys = [(r.security_id, r.last_trade) for r in RECEIPTS]
    assert len(set(keys)) == len(keys)
    actions = [(r.symbol, r.effective) for r in RECEIPTS if r.basis in TERMINAL]
    assert len(set(actions)) == len(actions)
    for r in RECEIPTS:
        assert re.fullmatch(r"\d{10}-\d{2}-\d{6}", r.accession)
        assert r.effective.toordinal() >= r.last_trade.toordinal() - 3
        assert r.basis in (*TERMINAL, "continuation", "redemption_estimate")
        if r.basis in ("stock_merger", "continuation"):
            assert r.recipient and r.recipient_id != r.security_id and r.units > 0
            if r.quote_from:
                assert r.recipient_id
                assert 0 < (r.quote_from - r.effective).days <= 10
        else:
            assert r.recipient is r.recipient_id is r.units is r.quote_from is None
            if r.basis == "worthless":
                assert r.cash is None
            else:
                assert r.cash > 0


@pytest.mark.parametrize(
    ("cash", "right", "expected"),
    [
        # The last close prices the right that comes with the cash.
        (14.5, "282CVR028", (0.0, "last_close", ["delisting_return_estimated"])),
        # The cash is a floor.
        (15.0, "931ESC019", (15.0 / 14.84 - 1, "cash_merger", ["delisting_return_estimated"])),
        # The right alone does not say what else was paid.
        (None, "282CVR028", (0.0, "last_close", ["delisting_return_estimated"])),
    ],
)
def test_a_right_that_never_traded_puts_a_floor_under_the_last_close(cash, right, expected):
    bars = _bars([("T", D[1], 14.84)])
    events = _gone([("ST", "T", D[1], "merger")])
    actions = _actions([(D[2], "T", "stock_merger", cash, right, 1.0)])
    row = derive(bars, _factors([]), HISTORY, events, actions, TYPES)
    value, basis, flags = row.select("delisting_return", "delisting_basis", "flags").row(0)
    assert (value, basis, flags) == (pytest.approx(expected[0]), *expected[1:])


def _merger_case(price, acquirer, *terms, later=()):
    """The delisting value of T, which last closed at *price*, under rows of merger terms.

    The rows of *later* are dated a day after those of *terms*.
    """
    bars = _bars([("T", D[1], price), ("ACQ", D[2], acquirer), ("ACQ", D[3], acquirer * 1.01)])
    events = _gone([("ST", "T", D[1], "merger")])
    seen: dict[str, int] = {}
    rows = []
    for day, (cash, new, shares) in [(D[2], t) for t in terms] + [(D[3], t) for t in later]:
        kind = "stock_merger" if shares else "cash_merger"
        seq = seen[kind] = seen.get(kind, -1) + 1
        rows.append((day, "T", kind, seq, cash, new, shares))
    found = []
    for order in (rows, rows[::-1]):
        actions = pl.DataFrame(order, schema=NO_ACTIONS.schema, orient="row")
        full = derive(bars, _factors([]), HISTORY, events, actions, TYPES)
        found.append(
            full.filter(symbol="T").select("delisting_return", "delisting_basis", "flags").row(0)
        )
    assert found[0] == found[1]
    value, basis, flags = found[0]
    assert flags in ([], ["delisting_return_estimated"])
    return price * (1 + value), basis, bool(flags)


@pytest.mark.parametrize(
    ("price", "acquirer", "cash", "terms"),
    [
        (69.0, 66.0, 25.0, (25.0, "ACQ", 0.667)),  # MMP repeats the cash leg
        (2.94, 14.0, 0.01974, (0.61, "ACQ", 0.1688)),  # ANH: a small payment made later
    ],
)
def test_cash_reported_beside_cash_and_shares_is_a_part_of_them(price, acquirer, cash, terms):
    value, basis, estimated = _merger_case(price, acquirer, (cash, None, None), terms)
    assert value == pytest.approx(terms[0] + terms[2] * acquirer)
    assert (basis, estimated) == ("stock_merger", False)


def test_shares_reported_beside_the_same_shares_with_cash_are_a_part_of_them():
    # GPP, and closed-end funds whose ratio comes twice at another rounding.
    both = _merger_case(12.0, 24.0, (2.5, "ACQ", 0.405), (None, "ACQ", 0.405))
    assert both == (pytest.approx(2.5 + 0.405 * 24.0), "stock_merger", False)
    twice = _merger_case(12.0, 12.2, (None, "ACQ", 0.98737), (None, "ACQ", 0.987366))
    assert twice == (pytest.approx(0.98737 * 12.2), "stock_merger", False)


@pytest.mark.parametrize(
    ("price", "acquirer", "expected", "basis"),
    [
        (11.04, 11.74, 11.74, "stock_merger"),  # PARA: who had not chosen got the share
        (12.0, 11.74, 11.74, "stock_merger"),
        (15.1, 11.74, 15.0, "cash_merger"),  # FL: who had not chosen got the cash
        (13.0, 11.0, 13.0, "last_close"),  # a mix, near neither
        (19.0, 11.0, 19.0, "last_close"),  # SG: the source leaves something out
    ],
)
def test_a_choice_of_cash_or_shares_is_worth_the_one_the_last_close_prices(
    price, acquirer, expected, basis
):
    options = ((15.0, None, None), (None, "ACQ", 1.0))
    assert _merger_case(price, acquirer, *options) == (pytest.approx(expected), basis, True)


def test_a_choice_with_mixed_terms_or_without_a_price_is_an_estimate():
    # TIXT: cash, shares, or half of each.
    mixed = ((4.5, None, None), (2.25, "ACQ", 0.136), (None, "ACQ", 0.273))
    half = pytest.approx(2.25 + 0.136 * 14.7)
    assert _merger_case(4.31, 14.7, *mixed) == (half, "stock_merger", True)
    # SWKH: two rows of shares and cash, prorated.
    pair = ((15.09, "ACQ", 0.5234), (0.74, "ACQ", 1.7264))
    assert _merger_case(15.9, 6.6, *pair) == (pytest.approx(15.9), "last_close", True)
    # MSBF and CZR: the source does not name the shares.
    assert _merger_case(10.4, 8.0, (18.0, None, None), (None, None, 1.3)) == (
        pytest.approx(10.4),
        "last_close",
        True,
    )
    assert _merger_case(12.37, 40.0, (12.41, None, None), (None, None, 0.30846)) == (
        pytest.approx(12.41),
        "cash_merger",
        True,
    )


def test_rows_of_one_merger_may_be_dated_days_apart():
    # TRTN: the cash first, then the cash with the shares.
    whole = _merger_case(79.55, 33.0, (54.61, None, None), later=[(54.61, "ACQ", 0.7585)])
    assert whole == (pytest.approx(54.61 + 0.7585 * 33.33), "stock_merger", False)
    # VMW: a choice whose cash comes later; who had not chosen got it.
    choice = _merger_case(142.48, 975.0, (None, "ACQ", 0.252), later=[(142.5, None, None)])
    assert choice == (pytest.approx(142.5), "cash_merger", True)
    # The same terms again, rounded differently or without the acquirer: the first date's price.
    for again in ((None, "ACQ", 0.6675003), (None, None, 0.6675)):
        both = _merger_case(16.0, 24.0, (None, "ACQ", 0.6675), later=[again])
        assert both == (pytest.approx(0.6675 * 24.0), "stock_merger", False)
    # A right reported later still came on top of the cash.
    right = _merger_case(5.6, 1.0, (5.5, None, None), later=[(None, "016CVR029", 1.0)])
    assert right == (pytest.approx(5.6), "last_close", True)


@pytest.mark.parametrize(
    ("price", "terms", "expected"),
    [
        (9.66, (0.36, None, None), None),  # HCAP: one part of the cash
        (13.5, (0.01, None, None), None),  # ASTSW: the redemption price of a warrant
        (0.0068, (3.17, None, None), None),  # CPTNW: the price of the share
        (7.17, (6.0, None, None), 6.0),  # SKYS: below the market, but near it
        (5.85, (None, "ACQ", 0.1598), None),  # one of two companies' shares
        (1.65, (None, "ACQ", 0.0713), 0.0713 * 18.2),  # RDBX: shares under a squeezed price
    ],
)
def test_terms_no_filing_confirms_far_from_the_last_close_give_way_to_it(price, terms, expected):
    bars = _bars([("T", D[1], price), ("ACQ", D[1], 18.2), ("ACQ", D[2], 18.2)])
    events = _gone([("ST", "T", D[1], "merger")])
    cash, new, shares = terms
    kind = "stock_merger" if shares else "cash_merger"
    actions = _actions([(D[2], "T", kind, cash, new, shares)])
    row = derive(bars, _factors([]), HISTORY, events, actions, TYPES).filter(symbol="T")
    value, basis, flags = row.select("delisting_return", "delisting_basis", "flags").row(0)
    if expected is None:
        assert (value, basis, flags) == (0.0, "last_close", ["delisting_return_estimated"])
    else:
        assert (value, basis, flags) == (pytest.approx(expected / price - 1), kind, [])


def test_what_the_acquirer_did_after_the_last_bar_is_a_return():
    # AKS: the terms were worth the last close; the acquirer then moved.
    bars = _bars([("T", D[1], 1.8), ("ACQ", D[1], 4.5), ("ACQ", D[2], 9.0)])
    events = _gone([("ST", "T", D[1], "merger")])
    actions = _actions([(D[2], "T", "stock_merger", None, "ACQ", 0.4)])
    row = derive(bars, _factors([]), HISTORY, events, actions, TYPES).filter(symbol="T")
    assert row.select("delisting_return", "delisting_basis", "flags").row(0) == (
        pytest.approx(1.0),
        "stock_merger",
        [],
    )


def test_a_close_without_a_trade_does_not_put_the_terms_in_doubt():
    # EDTX: the trust came back as cash after weeks of a frozen close.
    bars = _bars([("T", D[1], 63.24)]).with_columns(volume=pl.lit(0))
    events = _gone([("ST", "T", D[1], "merger")])
    actions = _actions([(D[2], "T", "cash_merger", 10.348, None, None)])
    row = derive(bars, _factors([]), HISTORY, events, actions, TYPES)
    assert row["delisting_return"].to_list() == [pytest.approx(10.348 / 63.24 - 1)]


@pytest.mark.parametrize(
    ("symbol", "price", "opening", "expected", "flags"),
    [
        ("MDP", 59.07, None, 16.99 + 42.18, []),
        ("GLOP", 8.63, None, 5.37 + 3.28, []),
        ("TAT", 0.246, None, 0.13, []),  # confirmed, however far off
        ("TTPH", 2.2, None, 2.2, ["delisting_return_estimated"]),
        ("AUY", 5.85, [(date(2023, 4, 3), 18.46)], 0.1598 * 18.46 + 3.015728, []),
        (
            "NFBK",
            15.31,
            [(date(2026, 7, 20), 24.5), (date(2026, 7, 21), 11.08)],
            8.0647423 + 0.6185258 * 11.08,
            ["delisting_return_estimated"],
        ),
    ],
)
def test_a_filing_completes_the_terms_the_source_gives_in_part(
    symbol, price, opening, expected, flags
):
    bars = [(*bar, 10) for bar in opening] if opening else None
    value, _, found = _receipt_case(symbol, price, opening=bars)
    assert (value, found) == (pytest.approx(expected / price - 1), flags)


def test_a_closing_dividend_counted_with_the_terms_stays_a_corporate_action():
    from usequity.datasets.corporate_actions.settlements import supplement
    from usequity.datasets.corporate_actions.source import SCHEMA

    history = pl.DataFrame(
        [("GLOP", None, date(2023, 7, 14), "BBG0069J9W96", "regular")],
        schema={**HISTORY.schema, "line": pl.String},
        orient="row",
    )
    rows = [
        {"ex_date": date(2023, 7, 13), "action_type": "cash_dividend", "cash": 3.28},
        {"ex_date": date(2023, 7, 17), "action_type": "cash_merger", "cash": 5.37},
    ]
    actions = pl.DataFrame([{"symbol": "GLOP", "seq": 0, **r} for r in rows], schema=SCHEMA)
    assert supplement(actions, history).equals(actions)


def test_a_row_adding_up_the_alternatives_is_not_one_of_them():
    # FSBC: $17.80 or 0.4394 EVBN, half of the shares each.
    rows = ((17.8, None, None), (17.8, "ACQ", 0.4394), (None, "ACQ", 0.4394))
    assert _merger_case(13.35, 24.4, *rows) == (pytest.approx(13.35), "last_close", True)


def test_cash_reported_beside_a_right_that_never_traded_is_still_a_floor():
    for right in ((5.5, "016CVR029", 1.0), (None, "016CVR029", 1.0)):
        assert _merger_case(5.6, 1.0, (5.5, None, None), right)[1:] == ("last_close", True)
        assert _merger_case(5.4, 1.0, (5.5, None, None), right) == (
            pytest.approx(5.5),
            "cash_merger",
            True,
        )


@pytest.mark.parametrize(
    ("symbol", "price", "first", "expected", "flags"),
    [
        ("RTN", 116.96, (date(2020, 4, 3), 51.0), 2.3348 * 51.0, []),
        ("AET", 212.70, (date(2018, 11, 28), 80.0), 145 + 0.8378 * 80.0, []),
        ("APC", 72.77, (date(2019, 8, 8), 46.0), 59 + 0.2934 * 46.0, []),
        # A contingent value right came on top.
        ("CELG", 108.24, (date(2019, 11, 21), 56.0), 106.0, ["delisting_return_estimated"]),
        ("RGC", 22.99, None, 23.0, []),
        # The new ticker's line starts in the directory after its first trade.
        ("CBS", 40.77, (date(2019, 12, 5), 39.8), 39.8, []),
        ("NYLD", 20.10, (date(2018, 9, 17), 20.0), 20.0, []),
    ],
)
def test_disclosed_terms_value_the_last_bar(symbol, price, first, expected, flags):
    owner = "unmapped" if symbol in ("CBS", "NYLD") else None
    opening = [(*first, 10)] if first else None
    value, _, found = _receipt_case(symbol, price, owner=owner, opening=opening)
    assert value == pytest.approx(expected / price - 1)
    assert found == flags


def _receipt_case(symbol, price, *, owner=None, opening=None, old=None, shift=0):
    from datetime import timedelta

    from usequity.datasets.corporate_actions.disclosures import RECEIPTS
    from usequity.datasets.corporate_actions.settlements import supplement
    from usequity.datasets.corporate_actions.source import SCHEMA
    from usequity.datasets.returns import batches

    r = next(r for r in RECEIPTS if r.symbol == symbol)
    sid = old or r.security_id
    day = r.last_trade + timedelta(days=shift)
    bars = [(symbol, day, price, 10)]
    spans = [(symbol, None, day, sid, "regular")]
    if r.recipient:
        if owner != "unmapped":
            spans.append((r.recipient, None, None, owner or r.recipient_id, "regular"))
        for when, close, volume in opening or ():
            bars.append((r.recipient, when, close, volume))
    history = pl.DataFrame(spans, schema={**HISTORY.schema, "line": pl.String}, orient="row")
    events = _gone([(sid, symbol, day, "continues")]).with_columns(event_date=pl.lit(day))
    actions = supplement(pl.DataFrame(schema=SCHEMA), history)
    data = pl.DataFrame(bars, schema=["symbol", "trade_date", "close", "volume"], orient="row")
    args = (data, _factors([]), history, events, actions, TYPES)
    full = derive(*args)
    assert batches.compute(*args, limit=1).equals(full)
    return full.filter(symbol=symbol).select("delisting_return", "delisting_basis", "flags").row(0)


def test_shares_are_priced_after_a_dividend_only_the_acquirers_holders_got():
    from usequity.datasets.corporate_actions.settlements import supplement
    from usequity.datasets.corporate_actions.source import SCHEMA

    old, new = "BBG001SFKFF1", "BBG01ZTXFLX8"
    last, closing, opening = date(2026, 10, 30), date(2026, 11, 2), date(2026, 11, 3)
    history = pl.DataFrame(
        [
            ("SUPN", None, last, old, "regular"),
            ("INDV", None, closing, new, "regular"),
            ("SUPN", opening, None, new, "regular"),
        ],
        schema={**HISTORY.schema, "line": pl.String},
        orient="row",
    )
    # The source names the acquirer by the ticker it had on the merger day.
    reported = {"symbol": "SUPN", "ex_date": closing, "action_type": "stock_merger", "seq": 0}
    reported |= {"new_symbol": "INDV", "new_shares": 1.5401, "kind": "stock", "source": "alpaca"}
    actions = supplement(pl.DataFrame([reported], schema=SCHEMA), history)
    assert actions["new_symbol"].to_list() == ["SUPN"]
    assert supplement(actions, history).equals(actions)
    bars = _bars([("SUPN", last, 41.92), ("INDV", closing, 36.28), ("SUPN", opening, 28.15)])
    events = _gone([(old, "SUPN", last, "merger")]).with_columns(event_date=pl.lit(closing))
    rows = derive(bars, _factors([]), history, events, actions, TYPES)
    row = rows.filter(trade_date=last).select("delisting_return", "delisting_basis", "flags")
    assert row.row(0) == (pytest.approx(1.5401 * 28.15 / 41.92 - 1), "stock_merger", [])


def test_delayed_plan_does_not_follow_the_ticker_or_another_exit():
    assert _receipt_case("SIVB", 106.04) == (-1.0, "worthless", [])
    for changes in (dict(old="another"), dict(shift=-1)):
        assert _receipt_case("SIVB", 106.04, **changes) == (
            None,
            None,
            ["delisting_return_missing"],
        )


def test_same_class_handover_uses_consolidated_shares_and_verified_successor():
    price = [(date(2016, 1, 5), 125.84, 500)]
    assert _receipt_case("WSH", 47.18, opening=price) == (
        pytest.approx(125.84 / 2.649 / 47.18 - 1),
        "continuation",
        [],
    )
    for owner in ("unmapped", "unrelated"):
        assert _receipt_case("WSH", 47.18, opening=price, owner=owner) == (
            None,
            "continuation",
            ["delisting_return_missing"],
        )


def test_issuer_redemption_estimate_is_flagged_even_if_nonzero():
    assert _receipt_case("FOXW", 10.12) == (
        pytest.approx(10.175 / 10.12 - 1),
        "redemption_estimate",
        ["delisting_return_estimated"],
    )


def test_quoted_units_must_match_the_shares_delivered():
    price = [(date(2022, 9, 16), 0.7349, 500), (date(2022, 9, 19), 6.08, 500)]
    assert _receipt_case("TYME", 0.3107, opening=price) == (
        pytest.approx(0.04382 * 6.08 / 0.3107 - 1),
        "stock_merger",
        [],
    )
    assert _receipt_case("TYME", 0.3107, opening=price[:1])[0] is None


def test_new_listing_before_directory_coverage_needs_exact_trade_and_no_conflict():
    first = [(date(2021, 10, 1), 9.35, 20)]
    assert _receipt_case("MAAC", 9.35, owner="unmapped", opening=first) == (0.0, "stock_merger", [])
    for owner, price in [
        ("other", first),
        ("unmapped", [(date(2021, 10, 4), 9.35, 20)]),
        ("unmapped", [(date(2021, 10, 1), 9.35, 0)]),
    ]:
        assert _receipt_case("MAAC", 9.35, owner=owner, opening=price)[0] is None


def test_filing_fills_only_matching_incomplete_exchange_and_is_repeatable():
    from usequity.datasets.corporate_actions.settlements import supplement
    from usequity.datasets.corporate_actions.source import SCHEMA

    day = date(2022, 9, 16)
    history = pl.DataFrame(
        [("TYME", None, day, "BBG002H2VCQ3", "regular")],
        schema={**HISTORY.schema, "line": pl.String},
        orient="row",
    )
    terms = dict(ex_date=day, symbol="TYME", source="alpaca", seq=0)
    actions = pl.DataFrame(
        [
            dict(**terms, action_type="stock_merger", new_shares=0.04382),
            dict(**terms, action_type="cash_dividend", cash=1.0),
        ],
        schema=SCHEMA,
    )
    filled = supplement(actions, history)
    assert filled["new_symbol"].to_list() == ["SYRS", None]
    assert filled.equals(supplement(filled, history))
    for changes in (dict(new_shares=pl.lit(0.4382)), dict(new_symbol=pl.lit("OTHER"))):
        with pytest.raises(ValueError, match="Conflicting"):
            supplement(actions.with_columns(**changes), history)


def test_closing_distribution_does_not_duplicate_a_merger_cash_leg():
    from usequity.datasets.corporate_actions.settlements import supplement
    from usequity.datasets.corporate_actions.source import SCHEMA

    last = date(2016, 11, 3)
    distribution = pl.DataFrame(
        [
            dict(
                symbol="FULL",
                ex_date=date(2016, 11, 4),
                action_type="cash_dividend",
                cash=0.24,
                seq=0,
            )
        ],
        schema=SCHEMA,
    )
    spans = pl.DataFrame(
        [("FULL", None, last, "BBG001T8L8R8", None)], schema=HISTORY.schema, orient="row"
    )
    applied = supplement(distribution, spans)
    assert applied.filter(action_type="stock_merger")["cash"].item() is None
    assert applied["cash"].sum() == 0.24
    with pytest.raises(ValueError, match="dividend"):
        supplement(distribution.with_columns(ex_date=pl.lit(last)), spans)
    assert _receipt_case("FULL", 2.67, opening=[(date(2016, 11, 4), 12.36, 110)]) == (
        pytest.approx((0.2219 * 12.36 + 0.24) / 2.67 - 1),
        "stock_merger",
        [],
    )


def test_same_ticker_changes_owner_at_the_close():
    assert _receipt_case(
        "ROVI", 22.42, opening=[(date(2016, 9, 7), 11.34, 345), (date(2016, 9, 8), 22.59, 224)]
    ) == (pytest.approx(22.59 / 22.42 - 1), "stock_merger", [])


def _otc_frame(**changes):
    target = {
        "security_id": "ST",
        "symbol": "T",
        "last_trade": D[0],
        "first_otc": D[1],
        "first_symbol": "TO",
        "otc_symbol": "TOQ",
        "notice_id": "123",
        "notice_date": D[2],
        "published": D[3],
        "evidence": "FINRA 12 | SEC example",
        "source": "finra",
        "outcome": "liquidation",
        "proceeds": 1.25,
        "new_shares": None,
        "new_symbol": None,
        "recipient_id": None,
    }
    return pl.DataFrame(
        [target | changes],
        schema_overrides={
            "new_symbol": pl.String,
            "recipient_id": pl.String,
            "new_shares": pl.Float64,
        },
    )


def _otc_result(otc, *, actions=NO_ACTIONS, frozen=False, recipient_volume=2):
    from usequity.datasets.returns import batches

    tape = _bars(
        [("T", D[0], 5.0), ("ACQ", D[1], 60.0), ("ACQ", D[2], 99.0), ("ACQ", D[3], 8.0)]
    ).with_columns(volume=pl.Series([0 if frozen else 10, 4, 0, recipient_volume]))
    args = (
        tape,
        _factors([]),
        HISTORY,
        _gone([("ST", "T", D[0], "bankruptcy")]),
        actions,
        TYPES,
    )
    full = derive(*args, otc=otc)
    assert batches.compute(*args, otc=otc, limit=1).equals(full)
    return full.filter(symbol="T").select("delisting_return", "delisting_basis", "flags").row(0)


def test_otc_cash_includes_interim_distributions_once():
    assert _otc_result(_otc_frame()) == (-0.75, "otc_liquidation", [])
    assert _otc_result(_otc_frame(outcome="cash_merger", proceeds=7.5)) == (
        0.5,
        "otc_cash_merger",
        [],
    )
    assert _otc_result(_otc_frame(outcome="no_recovery", proceeds=0.0)) == (
        -1.0,
        "otc_no_recovery",
        [],
    )


@pytest.mark.parametrize("changes", [{"symbol": "B"}, {"last_trade": D[1]}, {"security_id": "SB"}])
def test_otc_reused_symbol_or_different_last_bar_is_not_valued(changes):
    assert _otc_result(_otc_frame(**changes)) == (None, None, ["delisting_return_missing"])


def test_otc_stock_uses_traded_recipient_with_matching_identity_across_batches():
    deal = dict(outcome="stock_merger", new_symbol="ACQ", new_shares=0.5, proceeds=1.0)
    good = _otc_frame(**deal, recipient_id="SA")
    assert _otc_result(good) == (0.0, "otc_stock_merger", [])
    for result in (
        _otc_result(_otc_frame(**deal, recipient_id="SB")),
        _otc_result(good, recipient_volume=0),
    ):
        assert result == (None, "otc_stock_merger", ["delisting_return_missing"])


def test_otc_move_can_overlap_only_a_frozen_quote_and_must_not_duplicate_a_payment():
    with pytest.raises(ValueError, match="overlaps"):
        _otc_result(_otc_frame(first_otc=D[0]))
    assert _otc_result(_otc_frame(first_otc=D[0]), frozen=True)[:2] == (-0.75, "otc_liquidation")
    with pytest.raises(ValueError, match="Conflicting"):
        _otc_result(_otc_frame(), actions=_actions([(D[2], "T", "cash_merger", 4.0, None, None)]))


def test_reviewed_otc_input_invalidates_returns_and_replays_once(lake):
    from usequity.steps import derivations

    test_the_step_writes_returns_once_per_change_of_its_inputs(lake)
    with lake.write("review") as write:
        assert (
            write.put(
                "otc_settlements",
                _otc_frame(symbol="B", security_id="SB", last_trade=D[1], first_otc=D[2]),
            )
            == 1
        )
        write.commit()
    assert derivations.due(lake, "returns")
    report = Report()
    rederive(lake, report)
    rederive(lake, report)
    assert len(report.commits) == 1
    assert (
        lake.load("returns").filter(pl.col("trade_date") == D[1])["delisting_return"].item() == 0.25
    )


def test_deferred_cash_requires_matching_right_and_counts_the_initial_cash_once():
    from usequity.datasets.corporate_actions.disclosures import DEFERRED_CASH
    from usequity.datasets.returns import batches

    def value(r, actions, owner=None):
        sid = owner or r.security_id
        history = pl.DataFrame(
            [(r.symbol, None, r.last_trade, sid, "regular")],
            schema={**HISTORY.schema, "line": pl.String},
            orient="row",
        )
        bars = _bars([(r.symbol, r.last_trade, 10.0)])
        events = _gone([(sid, r.symbol, r.last_trade, "merger")]).with_columns(
            event_date=pl.lit(r.last_trade)
        )
        args = (bars, _factors([]), history, events, _actions(actions), TYPES)
        result = derive(*args)
        assert batches.compute(*args, limit=1).equals(result)
        return result.select("delisting_return", "delisting_basis", "flags").row(0)

    terms = {r.symbol: r for r in DEFERRED_CASH}
    trust = terms["SMTA"]
    merger = terms["STCN"]
    assert value(trust, []) == (pytest.approx(1.13 / 10 - 1), "cash_distribution", [])
    assert value(trust, [], owner="REUSED") == (0.0, "last_close", ["delisting_return_estimated"])
    with pytest.raises(ValueError, match="Overlapping"):
        value(trust, [(trust.last_trade, "SMTA", "cash_merger", 1.13, None, None)])
    event = (date(2025, 1, 29), "STCN", "stock_merger", 11.45, "858CVR038", 1.0)
    assert value(merger, [event]) == (pytest.approx(12.60 / 10 - 1), "cash_distribution", [])
    for wrong in (
        [],
        [event, event],
        [(*event[:3], 11.46, *event[4:])],
        [(*event[:4], "OTHER", 1.0)],
        [(*event[:-1], 2.0)],
    ):
        with pytest.raises(ValueError, match="right|merger consideration"):
            value(merger, wrong)
    with pytest.raises(ValueError, match="history"):
        trust._replace(payments=trust.payments * 2).proceeds([])


def test_otc_prorata_before_account_rounding_is_an_estimate_only_with_a_price():
    deal = _otc_frame(
        outcome="stock_merger",
        new_symbol="ACQ",
        new_shares=0.5,
        recipient_id="SA",
        proceeds=0.0,
        evidence="FINRA 12 | Pro rata estimate " + "a" * 64,
    )
    assert _otc_result(deal) == (
        pytest.approx(-0.2),
        "otc_stock_merger",
        ["delisting_return_estimated"],
    )
    assert _otc_result(deal, recipient_volume=0) == (
        None,
        "otc_stock_merger",
        ["delisting_return_missing"],
    )


def test_otc_properties_are_estimates_even_when_the_notice_matches_a_frozen_final_bar():
    deal = dict(outcome="property_estimate", evidence="FINRA 12 | Property estimate " + "a" * 64)
    expected = (-0.75, "otc_property_estimate", ["delisting_return_estimated"])
    assert _otc_result(_otc_frame(**deal)) == expected
    same = _otc_frame(**deal, first_otc=D[0] - timedelta(days=1), notice_date=D[0])
    assert _otc_result(same, frozen=True) == expected
    with pytest.raises(ValueError, match="overlaps"):
        _otc_result(same)


def test_a_security_starts_with_the_first_bar_it_traded_in():
    # A new holder of a ticker can begin with the old one's frozen close.
    bars = _bars([("T", D[0], 72.8), ("T", D[1], 13.8), ("T", D[2], 14.0)]).with_columns(
        volume=pl.Series([0, 500, 0])
    )
    found = derive(bars, _factors([]), HISTORY, NO_EVENTS, NO_ACTIONS, TYPES)
    assert found.sort("trade_date").select("prev_date", "ret").rows() == [
        (None, None),
        (None, None),
        (D[1], pytest.approx(14.0 / 13.8 - 1)),
    ]


def test_a_distribution_without_a_price_is_marked_on_the_return_it_leaves_out():
    # Under Armour's class C dividend: no bars are held under its first ticker.
    bars = _bars([("T", D[0], 84.0), ("T", D[1], 42.0)])
    factors = pl.DataFrame(
        [(D[1], "T", 1.0, 1.0, 1.0, ["missing_spin_off_price"])],
        schema=FACTORS_SCHEMA,
        orient="row",
    )
    found = derive(bars, factors, HISTORY, NO_EVENTS, NO_ACTIONS, TYPES)
    assert found.sort("trade_date")["flags"].to_list() == [[], ["missing_spin_off_price"]]
