"""Daily returns from bars and factors, and delisting returns on last bars."""

from __future__ import annotations

from datetime import date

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
NO_FILINGS = pl.DataFrame(schema={"cik": pl.String, "form": pl.String, "filed": pl.Date})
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
    found = derive(bars, factors, HISTORY, NO_EVENTS, NO_ACTIONS, NO_FILINGS, TYPES)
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
    found = derive(bars, _factors([]), history, events, actions, NO_FILINGS, TYPES).filter(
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
    # A target that filed a 425 had a stock part nobody priced: missing, not estimated.
    filed = pl.DataFrame({"cik": ["cik-S1"], "form": ["425"], "filed": [D[0]]})
    again = derive(bars, _factors([]), history, events, actions, filed, TYPES)
    assert again.filter(pl.col("symbol") == "NEW")["flags"].to_list() == [
        ["delisting_return_missing"]
    ]
    # A cash merger, and a worthless removal behind it, of the same ticker.
    cash = _actions(
        [(D[3], "T", "worthless", None, None, None), (D[2], "T", "cash_merger", 21.0, None, None)]
    )
    paid = derive(bars, _factors([]), history, events, cash, NO_FILINGS, TYPES)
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
    found = derive(bars, _factors([]), HISTORY, NO_EVENTS, NO_ACTIONS, NO_FILINGS, TYPES)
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
        NO_FILINGS,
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


def test_v2_to_v3_rebuild_is_once_and_preserves_return_rows(lake, monkeypatch):
    from dataclasses import replace

    from usequity.steps import derivations

    rule = derivations.DERIVATIONS["returns"]
    assert rule.version == 3
    with monkeypatch.context() as old:
        old.setitem(derivations.DERIVATIONS, "returns", replace(rule, version=2))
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
