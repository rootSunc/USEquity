"""The daily update as the scheduler runs it: every step, and a failing one not stopping the rest."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError
from equitylake_core.source import Fetcher, Policy, Response

from usequity import REGISTRY, USLake
from usequity.datasets.corporate_actions.source import SCHEMA
from usequity.market import BUILT_IN_ROLES
from usequity.roles import resolve
from usequity.steps.run import update

NOW = datetime(2026, 11, 18, 12, tzinfo=UTC)
MASSIVE_ONLY = resolve(BUILT_IN_ROLES, {"alpaca": "no", "massive": "", "sec": "no"}, {})


@pytest.fixture
def lake(tmp_path):
    try:
        made = USLake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))
    stored = pl.DataFrame(
        {
            "ex_date": [date(2026, 11, 2)],
            "symbol": ["AAA"],
            "action_type": ["cash_dividend"],
            "seq": [0],
            "cash": [0.5],
            "currency": ["USD"],
            "kind": ["regular"],
            "source": ["massive"],
        }
    )
    with made.write("seed") as write:
        write.put(
            "corporate_actions",
            stored.with_columns(
                *[
                    pl.lit(None, dtype=dtype).alias(c)
                    for c, dtype in SCHEMA.items()
                    if c not in stored.columns
                ]
            )
            .select(list(SCHEMA))
            .cast(SCHEMA),
        )
        write.commit()
    return made


def massive(asked):
    def transport(url, headers, timeout):
        asked.append(url)
        if "/splits" in url:
            return Response(200, json.dumps({"results": []}).encode())
        if "/dividends" in url:
            # The refresh asks for the last two weeks again: the stored dividend comes back too.
            results = [
                {
                    "ticker": "AAA",
                    "ex_dividend_date": day,
                    "cash_amount": cash,
                    "currency": "USD",
                    "dividend_type": "CD",
                    "id": f"d{day}",
                }
                for day, cash in (("2026-11-02", 0.5), ("2026-11-16", 0.25))
            ]
            return Response(200, json.dumps({"results": results}).encode())
        return Response(404, b"")

    return Fetcher({"massive": Policy("massive")}, transport=transport, sleep=lambda s: None)


def test_a_due_refresh_of_stored_actions_runs_to_the_end(lake):
    """The path every scheduled run took from 2026-11-18 and that crashed for six days."""
    asked: list[str] = []
    # The seed was just written, so the refresh is asked for rather than judged due.
    report = update(
        lake, now=NOW, fetcher=massive(asked), roles=MASSIVE_ONLY, identity=False, actions=True
    )
    assert report.failures == []
    assert any("/dividends" in url for url in asked)
    stored = lake.load("corporate_actions").sort("ex_date")
    assert stored["ex_date"].to_list() == [date(2026, 11, 2), date(2026, 11, 16)]


@pytest.mark.failing_step
def test_a_failing_step_is_reported_and_the_rest_still_run(lake, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr("usequity.steps.run._refresh_actions", broken)
    ran = []
    monkeypatch.setattr("usequity.steps.run._refresh_sec", lambda *a, **k: ran.append("sec"))
    roles = resolve(BUILT_IN_ROLES, {"alpaca": "no", "massive": "", "sec": ""}, {})
    report = update(lake, now=NOW, fetcher=massive([]), roles=roles, identity=False, actions=True)
    assert len(report.failures) == 1
    assert report.failures[0].startswith("corporate actions: failed")
    assert "RuntimeError: boom" in report.failures[0]
    assert ran == ["sec"]
    outcomes = {name: str(outcome.status) for name, outcome in report.outcomes.items()}
    assert outcomes["corporate actions"] == "failed" and outcomes["sec"] == "success"
    assert outcomes["security identity"] == "skipped"  # not asked for
    assert outcomes["retention"] == "blocked"  # never after a failure


def test_each_step_of_an_update_lands_in_the_run_table(lake, monkeypatch):
    from equitylake_core.app.steps import overall

    from usequity import health

    monkeypatch.setattr("usequity.steps.run._refresh_sec", lambda *a, **k: None)
    roles = resolve(BUILT_IN_ROLES, {"alpaca": "no", "massive": "", "sec": ""}, {})
    table = health.journal(lake.root)
    with table.run("update") as run:
        report = update(
            lake, now=NOW, fetcher=massive([]), roles=roles, identity=False, recorder=run
        )
        run.finish(overall(report.outcomes.values()))
    (recorded,) = table.runs()
    steps = {row["step"]: row for row in table.steps(recorded["run_id"])}
    assert list(steps) == list(report.outcomes)
    identity = steps["security identity"]
    assert (identity["status"], identity["reason"]) == ("skipped", "not_due")
    assert steps["sec"]["status"] == "success" and steps["retention"]["status"] == "success"
    assert recorded["status"] == str(overall(report.outcomes.values()))


def test_a_dividend_declared_years_ahead_does_not_move_the_refresh_window(lake):
    future = pl.DataFrame(
        {
            "ex_date": [date(2030, 12, 13)],
            "symbol": ["AAA"],
            "action_type": ["cash_dividend"],
            "seq": [0],
            "cash": [0.1],
            "currency": ["USD"],
            "kind": ["regular"],
            "source": ["massive"],
        }
    )
    with lake.write("declared") as write:
        write.put(
            "corporate_actions",
            future.with_columns(
                *[
                    pl.lit(None, dtype=t).alias(c)
                    for c, t in SCHEMA.items()
                    if c not in future.columns
                ]
            )
            .select(list(SCHEMA))
            .cast(SCHEMA),
        )
        write.commit()
    asked: list[str] = []
    update(lake, now=NOW, fetcher=massive(asked), roles=MASSIVE_ONLY, identity=False, actions=True)
    (url,) = [u for u in asked if "/dividends" in u]
    since = url.split("ex_dividend_date.gte=")[1][:10]
    # Two weeks before the last refresh (the seed, just now), not before 2030.
    assert since < "2030"


def test_an_update_rebuilds_factors_after_a_previous_bar_write(lake):
    with lake.write("backfilled-prices") as write:
        write.put(
            "daily_bars",
            pl.DataFrame(
                {
                    "symbol": ["AAA", "AAA"],
                    "trade_date": [date(2026, 10, 30), date(2026, 11, 2)],
                    "close": [10.0, 9.5],
                }
            ),
        )
        write.commit()
    first = update(lake, now=NOW)
    assert not first.failures
    assert lake.load("adj_factors")["dividend_factor"].to_list() == pytest.approx([0.95])
    assert not update(lake, now=NOW).commits


def test_daily_factors_see_the_filings_from_the_same_run(lake, monkeypatch):
    from usequity.steps import derivations

    def add_filing(*args):
        with lake.write("sec") as write:
            write.put(
                "filings",
                pl.DataFrame(
                    {
                        "cik": ["0000000001"],
                        "accession": ["A"],
                        "form": ["8-K"],
                        "filed": [NOW.date()],
                        "items": ["5.03"],
                        "accepted_at": [NOW],
                    }
                ),
            )
            write.commit()

    monkeypatch.setattr("usequity.steps.run._refresh_sec", add_filing)
    roles = resolve(BUILT_IN_ROLES, {"alpaca": "no", "massive": "", "sec": ""}, {})
    report = update(lake, now=NOW, fetcher=massive([]), roles=roles, identity=False, actions=True)
    assert not report.failures
    assert not derivations.due(lake, "adj_factors")


@pytest.mark.parametrize("bad", ["corporate_actions", "adj_factors"])
def test_partial_action_or_factor_refresh_rolls_back_both_tables(lake, monkeypatch, bad):
    from usequity.health import Report
    from usequity.steps import actions

    before = lake.snapshot()
    original = lake.load("corporate_actions")
    fresh = original.with_columns(
        ex_date=pl.lit(date(2026, 11, 16)),
        cash=pl.lit(-1.0 if bad == "corporate_actions" else 0.25),
    ).select(list(SCHEMA))
    factors = pl.DataFrame(
        {
            "ex_date": [date(2026, 11, 16)],
            "symbol": ["AAA"],
            "share_factor": [0.0 if bad == "adj_factors" else 1.0],
            "price_factor": [1.0],
            "dividend_factor": [1.0],
            "flags": [[]],
        },
        schema_overrides={"flags": pl.List(pl.String)},
    )
    monkeypatch.setattr(actions, "refreshed_on", lambda *_: None)
    monkeypatch.setattr(actions.corporate_actions, "fetch", lambda *args, **kwargs: fresh)
    monkeypatch.setattr(actions, "derive_factors", lambda *_: factors)
    with pytest.raises(ValueError, match=bad):
        actions.refresh(lake, massive([]), Report(), MASSIVE_ONLY, lambda _: None)
    assert lake.snapshot() == before
    assert lake.load("corporate_actions").equals(original)
