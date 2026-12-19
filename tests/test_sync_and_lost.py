"""One ``sync`` entry with its old names, and ``mark-lost``."""

from __future__ import annotations

from datetime import date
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
    assert "`usequity verify` is now `usequity check`" in capsys.readouterr().err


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
