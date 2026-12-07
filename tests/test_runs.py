"""A run is recorded when it starts, so one that never ends still shows."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest
from equitylake_core.extensions import ExtensionUnavailableError

from usequity import REGISTRY, USLake, health, versions


@pytest.fixture
def lake(tmp_path):
    try:
        return USLake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))


def _finish(lake, started, run_id, code=0):
    health.record_run(
        lake,
        health.Run(
            started=started,
            finished=datetime.now(UTC),
            exit=code,
            snapshots=1,
            missing=[],
            notes=0,
        ),
        run_id,
    )


def test_a_start_and_its_end_read_as_one_run_with_the_code_it_ran(lake):
    started = datetime.now(UTC)
    run_id = health.start_run(lake, started, {"usequity": "1@abc", "equitylake-core": "2@def"})
    (running,) = health.runs(lake)
    assert running["state"] == "running" and running["exit"] is None  # this process lives
    _finish(lake, started, run_id)
    (done,) = health.runs(lake)
    assert done["state"] == "ended" and done["exit"] == 0 and done["snapshots"] == 1
    assert done["code"] == {"usequity": "1@abc", "equitylake-core": "2@def"}


def test_a_start_whose_process_is_gone_is_an_interruption(lake):
    path = lake.root / health.RUNS
    path.parent.mkdir(parents=True, exist_ok=True)
    old = {
        "started": "2026-12-03T11:30:06+00:00",
        "finished": "2026-12-03T11:43:41+00:00",
        "exit": 0,
        "snapshots": 4,
        "missing": [],
        "notes": 1,
        "failed": [],
    }
    gone = {
        "event": "started",
        "run": "r1",
        "started": "2026-12-04T12:30:05+00:00",
        "pid": 2**22 + 12345,
        "code": {},
    }
    path.write_text(json.dumps(old) + "\n" + json.dumps(gone) + "\n", encoding="utf-8")
    started = datetime.now(UTC)
    _finish(lake, started, health.start_run(lake, started, {}))

    before, interrupted, after = health.runs(lake)
    assert before["state"] == "ended" and before["snapshots"] == 4  # a line from before starts
    assert interrupted["state"] == "interrupted" and interrupted["exit"] is None
    assert after["state"] == "ended"
    assert len(health.runs(lake, last=2)) == 2


def test_the_running_code_names_versions_and_commits():
    found = versions.running()
    assert set(found) == {"usequity", "equitylake-core"}
    assert all(value and value != "not installed" for value in found.values())
