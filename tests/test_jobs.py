"""The lake's job queue: terminal commands take turns, the timer and ``--detach`` queue work."""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest
from equitylake_core.app.jobs import JobState

from usequity import jobs
from usequity.cli import _ARGV, main


@pytest.fixture
def queued(monkeypatch):
    """Commands go through the queue, as they do outside the test suite."""
    monkeypatch.delenv(jobs.DIRECT_ENV, raising=False)
    monkeypatch.delenv(jobs.JOB_ENV, raising=False)
    monkeypatch.setenv(jobs.IDLE_ENV, "2")


@pytest.fixture
def lake(tmp_path) -> Path:
    root = tmp_path / "lake"
    assert main(["--root", str(root), "init"]) == 0
    # A queued sync runs in another process, out of the test's reach: the sources that
    # need no key are turned off so it asks none of them.
    with (root / "lake.toml").open("a", encoding="utf-8") as settings:
        for name in ("treasury", "finra", "openfigi"):
            settings.write(f"\n[sources.{name}]\nenabled = false\n")
    return root.resolve()


def _wait(predicate, seconds: float = 60.0) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.2)
    raise AssertionError("timed out")


def test_only_two_writes_conflict():
    assert jobs.conflicts_between(jobs.WRITE, jobs.WRITE)
    assert not jobs.conflicts_between(jobs.WRITE, "read")
    assert not jobs.conflicts_between("read", "read")


def test_a_job_is_named_by_the_command_typed_without_group_options(monkeypatch):
    import click

    from usequity.cli import _command_argv, cli

    token = _ARGV.set(("--root", "/x", "backfill", "--start", "2020-01-02", "--detach"))
    try:
        group = click.Context(cli, info_name="useq")
        ctx = click.Context(cli.commands["backfill"], parent=group, info_name="backfill")
        assert _command_argv(ctx) == ["backfill", "--start", "2020-01-02"]
    finally:
        _ARGV.reset(token)


def test_a_terminal_command_runs_as_a_job_of_the_lake(lake, queued):
    assert main(["--root", str(lake), "clean"]) == 0
    [job] = jobs.jobs(lake).list()
    assert job.payload["argv"] == ["clean"]
    assert job.state is JobState.DONE
    assert job.exit_code == 0
    assert job.requested_by == "terminal"
    assert job.runs_itself


def test_reads_and_previews_never_queue(lake, queued):
    assert main(["--root", str(lake), "clean", "--dry-run"]) == 0
    assert main(["--root", str(lake), "upgrade"]) in (0, 1)
    assert main(["--root", str(lake), "status"]) in (0, 1)
    assert jobs.jobs(lake).list() == []


def test_a_write_waits_for_the_write_already_running(lake, queued, capsys):
    # Another process holds a write job for a few seconds.
    holder = textwrap.dedent(
        f"""
        import time
        from pathlib import Path
        from usequity import jobs
        with jobs.turn(Path({str(lake)!r}), ["sync"], priority=30):
            print("holding", flush=True)
            time.sleep(4)
            jobs.finish(Path({str(lake)!r}), 0)
        """
    )
    env = {k: v for k, v in os.environ.items() if k not in (jobs.DIRECT_ENV, jobs.JOB_ENV)}
    other = subprocess.Popen(
        [sys.executable, "-c", holder], stdout=subprocess.PIPE, text=True, env=env
    )
    try:
        assert other.stdout.readline().strip() == "holding"
        started = time.monotonic()
        assert main(["--root", str(lake), "clean"]) == 0
        waited = time.monotonic() - started
    finally:
        other.wait(timeout=60)
    assert waited > 1.5
    assert "waiting for `useq sync`" in capsys.readouterr().err
    states = {tuple(job.payload["argv"]): job.state for job in jobs.jobs(lake).list()}
    assert states == {("sync",): JobState.DONE, ("clean",): JobState.DONE}


def test_detach_hands_the_command_to_the_executor(lake, queued, capsys):
    assert main(["--root", str(lake), "repair", "--coverage-only", "--detach"]) == 0
    [job] = jobs.jobs(lake).list()
    assert job.payload["argv"] == ["repair", "--coverage-only"]
    assert not job.runs_itself
    assert "queued `useq repair --coverage-only`" in capsys.readouterr().out

    def finished():
        found = jobs.jobs(lake).get(job.job_id)
        return found is not None and found.state in (JobState.DONE, JobState.INTERRUPTED)

    _wait(finished)
    done = jobs.jobs(lake).get(job.job_id)
    assert done.state is JobState.DONE, done.outcome
    assert Path(done.log_out).exists()


def test_the_timer_queues_the_day_and_the_executor_runs_it(lake, queued, monkeypatch):
    from usequity import health, schedule, verify

    monkeypatch.setattr(schedule, "claim", lambda root, at: object())
    assert main(["--root", str(lake), "schedule", "tick", "--at", "06:30"]) == 0
    [job] = jobs.jobs(lake).list()
    assert job.payload["argv"] == ["sync"]
    assert job.requested_by == "schedule"
    assert job.priority == jobs.PRIORITY["daily"]
    _wait(lambda: jobs.jobs(lake).get(job.job_id).state is not JobState.QUEUED)
    _wait(lambda: jobs.jobs(lake).get(job.job_id).state is not JobState.RUNNING, 120)
    assert jobs.jobs(lake).get(job.job_id).state is JobState.DONE
    assert "useq sync" in (lake / schedule.LOG).read_text()
    update, check = health.journal(lake).runs()
    assert check["job"] == "check"
    assert check["metadata"]["origin_run"] == update["run_id"]
    assert check["metadata"]["snapshot"] == verify.saved(lake)["snapshot"]


def test_status_lists_the_queue(lake, capsys):
    jobs.jobs(lake).submit(
        "command", {"argv": ["sync"]}, exclusion=jobs.WRITE, requested_by="schedule"
    )
    assert [job.payload["argv"] for job in jobs.active(lake)] == [["sync"]]
    main(["--root", str(lake), "status"])
    out = capsys.readouterr().out
    assert "job queue" in out
    assert "queued   useq sync  (from schedule" in out
