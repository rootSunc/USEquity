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


def test_backfill_without_identity_does_not_report_success(root, monkeypatch, capsys):
    monkeypatch.setenv("APCA_API_KEY_ID", "x")
    monkeypatch.setenv("APCA_API_SECRET_KEY", "y")
    code = main(["--root", str(root), "sync", "--start", "2024-01-02", "--end", "2024-01-03"])
    assert code == 2
    assert "security identity is empty" in capsys.readouterr().out


def test_init_update_status_load(root, capsys, tmp_path):
    assert main(["--root", str(root), "update"]) == 0
    assert "trading_calendar:" in capsys.readouterr().out
    assert main(["--root", str(root), "update"]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == "up to date"

    assert main(["--root", str(root), "status"]) == 0
    status = capsys.readouterr().out
    assert "trading_calendar" in status and "1994-01-03" in status

    out = tmp_path / "january.parquet"
    arguments = ["--root", str(root), "load", "trading_calendar"]
    assert (
        main([*arguments, "--start", "2024-01-01", "--end", "2024-01-31", "--out", str(out)]) == 0
    )
    assert pl.read_parquet(out).height == 21
    assert (
        main(
            [*arguments, "--columns", "trade_date,early_close", "--out", str(tmp_path / "all.csv")]
        )
        == 0
    )
    assert (
        (tmp_path / "all.csv").read_text().startswith("trade_date,early_close\n1994-01-03,false\n")
    )


def test_a_redirected_table_survives_a_legacy_code_page(root, tmp_path, monkeypatch):
    out = tmp_path / "out.txt"
    with open(out, "w", encoding="cp1252") as stream:
        monkeypatch.setattr("sys.stdout", stream)
        assert main(["--root", str(root), "query", "SELECT 1 AS one"]) == 0
    assert "one" in out.read_text(encoding="utf-8")


def test_a_problem_is_one_line_and_a_failing_exit(root, capsys, tmp_path):
    assert main(["--root", str(tmp_path / "nowhere"), "status"]) == 1
    assert "no lake at" in capsys.readouterr().err
    assert main(["--root", str(root), "load", "trading_calendar", "--out", "calendar.txt"]) == 1
    assert "--out must end in" in capsys.readouterr().err


def test_a_composite_query_uses_one_snapshot_during_a_publish(root, monkeypatch):
    from datetime import date

    from equitylake_core import lake as core_lake

    lake = open_lake(root)
    day = date(2026, 11, 27)
    bars = pl.DataFrame({"trade_date": [day], "symbol": ["AAPL"], "close": [100.0]})
    with lake.write("first") as write:
        write.put("daily_bars", bars)
        old = write.commit().snapshot

    actual_read = core_lake.load
    snapshots = []

    def interleaved(catalog, spec, *, snapshot, **options):
        frame = actual_read(catalog, spec, snapshot=snapshot, **options)
        snapshots.append(snapshot)
        if spec.name == "security_attributes" and len(snapshots) == 1:
            with lake.write("second") as write:
                write.put("daily_bars", bars.with_columns(close=pl.lit(200.0)))
                write.commit()
        return frame

    monkeypatch.setattr(core_lake, "load", interleaved)
    assert lake.load("daily_bars")["close"].to_list() == [100.0]
    assert set(snapshots) == {old}
    assert lake.load("daily_bars")["close"].to_list() == [200.0]


def test_snapshot_before_a_dataset_was_created_reads_empty_rows(root):
    from datetime import date

    lake = open_lake(root)
    day = date(2026, 11, 27)
    with lake.write("bar") as write:
        write.put(
            "daily_bars", pl.DataFrame({"trade_date": [day], "symbol": ["SPY"], "close": [100.0]})
        )
        before = write.commit().snapshot
    with lake.write("calendar-and-close") as write:
        write.put("trading_calendar", pl.DataFrame({"trade_date": [day]}))
        write.put(
            "official_closes",
            pl.DataFrame(
                {
                    "trade_date": [day],
                    "symbol": ["SPY"],
                    "price": [101.0],
                    "basis": ["official_close"],
                }
            ),
        )
        write.commit()

    assert lake.load("daily_bars", snapshot=before)["close"].to_list() == [100.0]
    old_closes = lake.load("official_closes", snapshot=before, columns=["price"])
    assert old_closes.is_empty() and old_closes.schema["price"] == pl.Float64
    old_calendar = lake.load("trading_calendar", snapshot=before, columns=["trade_date"])
    assert old_calendar.is_empty() and old_calendar.schema == {"trade_date": pl.Date}


def test_the_root_comes_from_the_argument_then_the_environment(root, monkeypatch):
    monkeypatch.setenv(ROOT_ENV, str(root))
    assert lake_root() == root
    assert lake_root("elsewhere").name == "elsewhere"
    assert open_lake().root == root.resolve()
    monkeypatch.delenv(ROOT_ENV)
    assert lake_root() == Path("~/usequity").expanduser()


def test_demo_builds_sample_lake_and_prints_delisting_bias(tmp_path, capsys):
    from usequity.cli import main

    target = tmp_path / "demo-lake"
    assert main(["demo", "--dir", str(target)]) == 0
    out = capsys.readouterr().out
    assert "created" in out
    assert "+11.59%" in out
    assert "-2.41%" in out
    assert "DEAD" in out and "cash_merger" in out
    assert (target / "catalog.sqlite").is_file()

    # Running a second time reuses the existing demo lake without rebuilding.
    assert main(["demo", "--dir", str(target)]) == 0
    again = capsys.readouterr().out
    assert "using existing" in again


def test_help_groups_every_command_without_other_bucket(capsys):
    assert main(["--help"]) == 0
    out = capsys.readouterr().out
    assert "\nOther:\n" not in out
    assert "Start here:" in out and "Run the pipeline:" in out
    assert "Check the lake:" in out and "Use the lake:" in out
    for name in ("demo", "sync", "check", "mcp", "serve", "quote"):
        assert f"\n  {name}" in out


def test_mcp_print_config_outputs_ready_snippets(tmp_path, capsys):
    import json

    root = tmp_path / "lake"
    assert main(["--root", str(root), "init"]) == 0
    capsys.readouterr()

    assert main(["--root", str(root), "mcp", "--print-config", "claude-code"]) == 0
    out = capsys.readouterr()
    assert "claude mcp add usequity --" in out.out
    assert str(root.resolve()) in out.out
    assert "Run this in a terminal:" in out.err

    assert main(["--root", str(root), "mcp", "--print-config", "cursor"]) == 0
    out = capsys.readouterr()
    payload = json.loads(out.out)
    assert "usequity" in payload["mcpServers"]
    assert str(root.resolve()) in payload["mcpServers"]["usequity"]["args"]

    assert main(["--root", str(root), "mcp", "--print-config", "vscode"]) == 0
    out = capsys.readouterr()
    payload = json.loads(out.out)
    assert payload["servers"]["usequity"]["type"] == "stdio"
