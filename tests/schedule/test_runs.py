"""A run is recorded when it starts, so one that never ends still shows."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest
from equitylake_core.app.steps import Status
from equitylake_core.extensions import ExtensionUnavailableError

from usequity import REGISTRY, USLake, health, versions
from usequity.maintenance import upgrade


@pytest.fixture
def lake(tmp_path):
    try:
        return USLake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))


def test_a_run_reads_as_running_then_as_how_it_ended(lake):
    table = health.journal(lake.root)
    with table.run("update", code={"usequity": "1@abc", "equitylake-core": "2@def"}) as run:
        (running,) = health.runs(lake)
        assert running["status"] == "running" and running["exit"] is None
        run.finish(Status.SUCCESS, exit=0, snapshots=1, missing=[], notes=0, failed=[])
    (done,) = health.runs(lake)
    assert done["status"] == "success" and done["exit"] == 0 and done["snapshots"] == 1
    assert done["code"] == {"usequity": "1@abc", "equitylake-core": "2@def"}


def test_a_started_run_whose_lock_is_held_elsewhere_is_running_however_old(lake):
    table = health.journal(lake.root)
    table.record("r1", "update", started_at="2026-12-01T11:30:05+00:00")
    code = (
        "import sys\nfrom pathlib import Path\nfrom equitylake_core.runs import run_lock\n"
        f"with run_lock(Path({str(lake.root)!r}), 'r1'):\n"
        "    print('held', flush=True)\n    sys.stdin.read()\n"
    )
    child = subprocess.Popen(
        [sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    )
    try:
        assert child.stdout.readline().strip() == "held"
        assert health.runs(lake)[0]["status"] == "running"
    finally:
        child.stdin.close()
        child.wait()
    assert health.runs(lake)[0]["status"] == "interrupted"


def test_the_old_run_log_moves_into_the_run_table_by_upgrade(lake):
    path = lake.root / health.RUN_LOG
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        # A line from before runs recorded their start.
        {
            "started": "2026-12-03T11:30:06+00:00",
            "finished": "2026-12-03T11:43:41+00:00",
            "exit": 0,
            "snapshots": 4,
            "missing": [],
            "notes": 1,
            "failed": [],
        },
        {"event": "started", "run": "r1", "started": "2026-12-04T12:30:05+00:00", "code": {}},
        {
            "event": "started",
            "run": "r2",
            "started": "2026-12-05T11:30:05+00:00",
            "code": {"usequity": "1.0.0@1b4719486033"},
        },
        {
            "event": "finished",
            "run": "r2",
            "started": "2026-12-05T11:30:05+00:00",
            "finished": "2026-12-05T11:50:05+00:00",
            "exit": 3,
            "snapshots": 3,
            "missing": [],
            "notes": 1,
            "failed": ["sec"],
        },
    ]
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    assert [m.id for m in upgrade.owed(lake.root)] == ["run-log-table"]
    assert health.import_run_log(lake.root) == {"runs": 3, "affected": 3}  # a dry run
    assert path.exists() and health.runs(lake) == []
    done = upgrade.apply(lake.root, "1.0.0")
    assert upgrade.owed(lake.root) == []
    assert [(step["id"], step["affected"]) for step in done["migrations"]] == [("run-log-table", 3)]
    assert not path.exists() and path.with_name("runs.jsonl.imported").exists()
    before, gone, ended = health.runs(lake)
    assert before["status"] == "success" and before["snapshots"] == 4
    assert gone["status"] == "interrupted" and gone["exit"] is None
    assert ended["status"] == "failed" and ended["reason"] == "exit_3"
    assert ended["failed"] == ["sec"] and ended["code"] == {"usequity": "1.0.0@1b4719486033"}


def test_the_running_code_names_versions_and_commits():
    found = versions.running()
    assert set(found) == {"usequity", "equitylake-core"}
    assert all(value and value != "not installed" for value in found.values())
