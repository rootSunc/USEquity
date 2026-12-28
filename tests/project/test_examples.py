"""Each example runs on the sample lake."""

from __future__ import annotations

import importlib.util
from datetime import date
from pathlib import Path

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError
from equitylake_core.lake import Lake

from usequity.sample import DEAD_ID, LATE_ID, build

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


def _example(name: str):
    path = EXAMPLES / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def lake(tmp_path):
    try:
        return build(tmp_path / "lake")
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))


def test_momentum_keeps_a_name_that_later_delists(lake):
    found = _example("momentum").run(lake.root)
    assert found["cut"] == date(2024, 1, 17)
    assert DEAD_ID not in found["ranked"]
    assert found["delisted_in_rank"] == [LATE_ID]
    assert found["coverage"]["unavailable_at_cut"] == 1
    assert found["held"]


def test_earnings_drift_measures_the_reaction_window(lake):
    found = _example("earnings_drift").run(lake.root)
    assert len(found["events"]) == 1
    assert found["events"][0]["symbol"] == "WIN"
    assert found["events"][0]["sessions"] == 3
    assert found["events"][0]["drift"] > 0


def test_delisting_returns_change_the_portfolio(lake):
    found = _example("delisting_returns").run(lake.root)
    assert found["delistings"] == 2
    assert found["coverage"]["estimated"] == 1
    assert sorted(found["symbols"]) == ["DEAD", "LATE"]
    assert found["with"] < found["without"]


def test_survivors_overstate_the_starting_portfolio(lake):
    found = _example("survivorship_bias").run(lake.root)
    assert (found["stocks"], found["delisted"], found["unknown_payouts"]) == (4, 2, 0)
    assert found["overstated_by"] == found["survivors_only"] - found["all_stocks"] > 0


def test_survivorship_portfolio_reinvests_delisting_payouts():
    first, second = date(2024, 1, 3), date(2024, 1, 4)
    rows = pl.DataFrame(
        {
            "security_id": ["stays", "stays", "leaves"],
            "trade_date": [first, second, first],
            "ordinary": [1.0, 1.1, 1.0],
            "terminal": [1.0, 1.0, 0.5],
        }
    )
    # Half of one position is lost, then all the remaining money earns 10%.
    assert _example("survivorship_bias")._growth(rows) == pytest.approx(0.75 * 1.1 - 1)


def test_reaction_window_boundaries_and_same_issuer_classes(lake):
    drift = _example("earnings_drift")
    assert drift.run(lake.root, end=date(2024, 1, 17))["coverage"]["outside_or_no_reaction"] == 1
    assert drift.run(lake.root, end=date(2024, 1, 19))["coverage"]["short_calendar"] == 1
    # Earlier delisting is outside its valid interval even with the same issuer.
    securities = Lake.load(lake, "securities").with_columns(cik=pl.lit("0000000001"))
    with lake.write("one-issuer") as w:
        w.replace("securities", securities)
        w.commit()
    valid = drift.run(lake.root, start=date(2024, 1, 18))
    assert {r["symbol"] for r in valid["events"]} == {"WIN", "LOSE", "LATE"}
    assert valid["coverage"]["covered_announcements"] == 1
    # A missing reaction, a halt and a missing middle return all have later
    # observations, none of which can replace the missing session.
    bars = Lake.load(lake, "daily_bars").with_columns(
        volume=pl.when(
            (pl.col("symbol") == "WIN")
            & pl.col("trade_date").is_in([date(2024, 1, 17), date(2024, 1, 19)])
        )
        .then(0)
        .otherwise(pl.col("volume"))
    )
    returns = Lake.load(lake, "returns").filter(
        ~(
            ((pl.col("symbol") == "LOSE") & (pl.col("trade_date") == date(2024, 1, 18)))
            | ((pl.col("symbol") == "LATE") & (pl.col("trade_date") == date(2024, 1, 19)))
        )
    )
    with lake.write("halt") as w:
        w.replace("daily_bars", bars)
        w.replace("returns", returns)
        w.commit()
    found = drift.run(lake.root)
    assert not found["events"] and found["coverage"]["incomplete_or_suspended"] == 3
    assert "S_WIN" not in _example("momentum").run(lake.root)["ranked"]


def test_no_ordinary_return_or_missing_terminal_removes_both_weights(lake):
    returns = Lake.load(lake, "returns")
    early = pl.col("symbol").eq("DEAD") & pl.col("delisting_return").is_not_null()
    late = pl.col("symbol").eq("LATE") & pl.col("delisting_return").is_not_null()
    rows = returns.with_columns(
        ret=pl.when(early).then(None).otherwise(pl.col("ret")),
        retx=pl.when(early).then(None).otherwise(pl.col("retx")),
        flags=pl.when(early)
        .then(pl.lit(["stale_prev"]))
        .when(late)
        .then(pl.lit(["delisting_return_missing"]))
        .otherwise(pl.col("flags")),
        delisting_return=pl.when(late).then(None).otherwise(pl.col("delisting_return")),
        delisting_basis=pl.when(late).then(None).otherwise(pl.col("delisting_basis")),
    )
    with lake.write("terminal") as w:
        assert w.replace("returns", rows) == rows.height
        w.commit()
    found = _example("delisting_returns").run(lake.root)
    assert (
        found["coverage"]["excluded_terminal_values"] == found["coverage"]["missing_terminal"] == 1
    )
    assert found["without"] == found["with"] and not found["delistings"]
    assert found["coverage"]["paired_rows"] == returns.height - 6
