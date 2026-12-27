"""One ``sync`` entry with its old names, and ``mark-lost``."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from usequity import open_lake
from usequity.cli import main
from usequity.services import lost


@pytest.fixture
def lake(tmp_path) -> Path:
    root = tmp_path / "lake"
    assert main(["--root", str(root), "init"]) == 0
    return root.resolve()


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["sync", "--replace"], "--replace needs --start"),
        (["sync", "--start", "2024-01-02", "--since", "2024-01-01"], "cannot be used with --start"),
        (
            ["sync", "--start", "2024-01-02", "--uncovered", "--replace"],
            "--uncovered and --replace cannot be used together",
        ),
    ],
)
def test_sync_refuses_mixed_options(lake, capsys, argv, message):
    assert main(["--root", str(lake), *argv]) == 2
    assert message in capsys.readouterr().err


def test_old_names_still_work_and_say_so(lake, capsys):
    assert main(["--root", str(lake), "verify"]) in (0, 1)
    assert "`useq verify` is now `useq check`" in capsys.readouterr().err


def test_mark_lost_needs_a_reason_and_a_dataset_filled_by_day(lake):
    with pytest.raises(ValueError, match="--reason"):
        lost.mark_lost(
            open_lake(lake), "daily_bars", date(2024, 1, 2), date(2024, 1, 2), reason=" "
        )
    with pytest.raises(ValueError, match="refreshed whole"):
        lost.mark_lost(open_lake(lake), "filings", date(2024, 1, 2), date(2024, 1, 2), reason="x")


def test_mark_lost_command_previews_without_apply(lake, capsys):
    argv = ["--root", str(lake), "mark-lost", "daily_bars", "--start", "2024-01-01"]
    assert main([*argv, "--end", "2024-01-31", "--reason", "gone"]) == 0
    assert "nothing to mark lost" in capsys.readouterr().out


def test_every_cli_choice_round_trips_at_its_actual_grain(lake, capsys):
    from usequity import cli, console, health
    from usequity.steps import calendar

    expected = {
        "daily_bars": "2024-01-03",
        "official_closes": "2024-01-03",
        "short_volume": "2024-01-03",
        "short_interest": "2024-01",
        "fails_to_deliver": "2024-01",
        "insider_transactions": "2024Q1",
        "insider_owners": "2024Q1",
        "institutional_holdings": "2024Q1",
        "institutional_reports": "2024Q1",
    }
    choices = next(p.type.choices for p in cli.mark_lost_command.params if p.name == "dataset")
    assert set(choices) == set(expected)
    db = open_lake(lake)
    day = date(2024, 1, 3)
    calendar.commit(db, date(2025, 1, 1))
    now = datetime(2025, 1, 1, tzinfo=UTC)
    for name in choices:
        marked = lost.mark_lost(db, name, day, day, reason="retired feed", apply=True, now=now)
        assert marked.cells == [(expected[name], "")]
        assert health.lost_periods(db, name) == {expected[name]}
    for cmd in ("status", "check"):
        assert main(["--root", str(lake), cmd]) in (0, 1)
        assert capsys.readouterr().out.count("retired feed") == len(choices)
    ui = console.build(lake)
    assert len([c for c in ui.report().checks if "retired feed" in c.detail]) == len(choices)
    for name in choices:
        assert lost.mark_lost(db, name, day, day, reason=None, withdraw=True, apply=True).applied
        assert lost.mark_lost(db, name, day, day, reason="preview", now=now).states == {"gap": 1}
    assert not any("retired feed" in c.detail for c in ui.report().checks)
    assert (
        main(["--root", str(lake), "sync", "--dataset", "short_interest", "--start", str(day)]) == 2
    )
