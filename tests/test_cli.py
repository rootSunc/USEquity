"""The command line, end to end on a lake in a temporary directory."""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError

from usequity import ROOT_ENV, lake_root, open_lake
from usequity.cli import main


@pytest.fixture
def root(tmp_path):
    target = tmp_path / "lake"
    try:
        assert main(["--root", str(target), "init"]) == 0
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))
    return target


def test_init_update_status_load(root, capsys, tmp_path):
    assert main(["--root", str(root), "update"]) == 0
    assert "trading_calendar:" in capsys.readouterr().out
    assert main(["--root", str(root), "update"]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == "up to date"

    assert main(["--root", str(root), "status"]) == 0
    status = capsys.readouterr().out
    assert "trading_calendar" in status and "2016-01-04" in status

    out = tmp_path / "january.parquet"
    arguments = ["--root", str(root), "load", "trading_calendar"]
    assert (
        main([*arguments, "--start", "2024-01-01", "--end", "2024-01-31", "--out", str(out)]) == 0
    )
    assert pl.read_parquet(out).height == 21
    assert (
        main([*arguments, "--columns", "date,early_close", "--out", str(tmp_path / "all.csv")]) == 0
    )
    assert (tmp_path / "all.csv").read_text().startswith("date,early_close\n2016-01-04,false\n")


def test_a_problem_is_one_line_and_a_failing_exit(root, capsys, tmp_path):
    assert main(["--root", str(tmp_path / "nowhere"), "status"]) == 1
    assert "no lake at" in capsys.readouterr().err
    assert main(["--root", str(root), "load", "trading_calendar", "--out", "calendar.txt"]) == 1
    assert "--out must end in" in capsys.readouterr().err


def test_the_root_comes_from_the_argument_then_the_environment(root, monkeypatch):
    monkeypatch.setenv(ROOT_ENV, str(root))
    assert lake_root() == root
    assert lake_root("elsewhere").name == "elsewhere"
    assert open_lake().root == root.resolve()
    monkeypatch.delenv(ROOT_ENV)
    assert lake_root() == Path("~/usequity").expanduser()
