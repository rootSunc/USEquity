"""The lake's job queue: every command that writes takes its turn, from wherever it starts.

One queue per lake, the core's (`equitylake_core.app.jobs`), in the run table's
file (``logs/runs.sqlite``), and at most one executor per lake
(`equitylake_core.app.executor`). Three ways in:

* a command typed at a terminal (:func:`turn`): it queues itself, waits behind
  conflicting work instead of failing on a busy lock, then runs right here,
  with this terminal's output and environment. Ctrl-C while it waits or runs
  withdraws it;
* ``--detach`` (:func:`detach`): the same command is handed to the executor,
  which runs it in a worker process; the terminal returns at once;
* the schedule (:func:`submit`): the timer's tick queues the day's update and
  starts an executor if none is running. The executor leaves after ten idle
  minutes, so nothing stays resident.

What may run together is the job's lock class (:func:`conflicts_between`):
commands that write the lake take turns; reads never queue. A write also
waits while lake maintenance holds the lake to itself.

Inside a job (a worker, or a terminal command that took its turn) the
command runs directly: :data:`JOB_ENV` is set. The test suite runs
everything directly with :data:`DIRECT_ENV`.

``python -m usequity.jobs executor --root DIR`` runs the queue;
``python -m usequity.jobs worker --root DIR JOB`` is how the executor starts a job.
"""

from __future__ import annotations

import argparse
import contextlib
import logging
import os
import secrets
import sys
from collections.abc import Iterator, Sequence
from dataclasses import replace
from datetime import datetime
from importlib.util import find_spec
from pathlib import Path

from equitylake_core.app.executor import (
    Executor,
    WorkerLaunch,
    ensure_executor,
    job_session,
    run_here,
)
from equitylake_core.app.jobs import (
    ACTIVE,
    Job,
    Jobs,
    shown_state,
    take_job_env,
    write_job_env,
)
from equitylake_core.lock import LockLevel, LockUnavailable, file_lock, lake_lock_path

from usequity import health, versions
from usequity.schedule.sync_window import lock_dir

if find_spec("equitylake_core.app.batch") is None:
    # Core 0.4 serializes writers per lake. Core 0.5 also coordinates local lakes.
    batch_slot = contextlib.nullcontext
else:
    from equitylake_core.app.batch import batch_slot

__all__ = [
    "DIRECT_ENV",
    "IDLE_ENV",
    "JOB_ENV",
    "PRIORITY",
    "USMarket",
    "WRITE",
    "active",
    "conflicts_between",
    "detach",
    "jobs",
    "lock_dir",
    "submit",
    "turn",
]

logger = logging.getLogger(__name__)

#: Set inside a job; a command that sees it runs directly, as part of that job.
JOB_ENV = "USEQUITY_JOB_ID"
#: Run commands directly, outside the queue (the test suite, debugging).
DIRECT_ENV = "USEQUITY_RUN_DIRECT"
#: Seconds an idle executor waits before it exits (default ten minutes).
IDLE_ENV = "USEQUITY_EXECUTOR_IDLE_SECONDS"

#: The one lock class of commands that write the lake.
WRITE = "write"

#: Higher runs first. The day's update can only fetch today's snapshots today;
#: a window a person asked for comes next; backfills, repairs and upkeep last.
PRIORITY = {"daily": 30, "tail": 20, "window": 10, "upkeep": 0}

JOBS = health.RUNS
EXECUTOR_LOG = Path("logs") / "executor.log"


def jobs(root: Path) -> Jobs:
    """The lake's queue: the job tables beside its run table."""
    return Jobs(Path(root) / JOBS)


def active(root: Path) -> list[Job]:
    """The lake's queued and running jobs, as their locks show them (a dead one is not listed)."""
    path = Path(root) / JOBS
    if not path.exists():
        return []
    found = []
    for job in jobs(root).list():
        state = shown_state(job, lock_dir(root))
        if state in ACTIVE:
            found.append(replace(job, state=state))
    return found


def conflicts_between(a: str, b: str) -> bool:
    """Whether jobs of lock classes *a* and *b* must not run at the same time."""
    return a == WRITE and b == WRITE


def _maintenance_held(root: Path) -> bool:
    """Whether lake maintenance holds the lake to itself."""
    path = lake_lock_path(root).with_name("maintenance.lock")
    if not path.exists():
        return False
    try:
        with file_lock(path, timeout=0, shared=True, level=LockLevel.LEAF):
            return False
    except (LockUnavailable, OSError):
        return True


class USMarket:
    """The executor's questions, answered for one US lake."""

    def __init__(self, root: Path):
        self.root = Path(root)

    def conflicts(self, a: Job, b: Job) -> bool:
        return conflicts_between(a.exclusion, b.exclusion)

    def blocked(self, job: Job) -> bool:
        return job.exclusion == WRITE and _maintenance_held(self.root)

    def worker(self, job: Job) -> WorkerLaunch:
        # The submitter's environment (its credentials and settings), else ours.
        env = take_job_env(lock_dir(self.root), job.job_id) or dict(os.environ)
        env[JOB_ENV] = job.job_id
        argv = [sys.executable, "-m", "usequity.jobs", "worker", "--root", str(self.root)]
        cwd = job.payload.get("cwd")
        return WorkerLaunch(
            argv=[*argv, job.job_id],
            env=env,
            cwd=cwd if isinstance(cwd, str) and Path(cwd).is_dir() else None,
        )


def _code_version() -> str:
    found = versions.running()
    return f"usequity {found['usequity']}; core {found['equitylake-core']}"


def launcher(root: Path) -> list[str]:
    """The command that starts this code's executor for the lake at *root*."""
    argv = [sys.executable, "-m", "usequity.jobs", "executor", "--root", str(root)]
    idle = os.environ.get(IDLE_ENV)
    return [*argv, "--idle-exit", idle] if idle else argv


def start(root: Path) -> bool:
    """Start the lake's executor unless one runs; True when one was started."""
    return ensure_executor(
        lock_dir(root),
        launcher(root),
        env=dict(os.environ),
        cwd=os.getcwd(),
        log=Path(root) / EXECUTOR_LOG,
    )


def submit(
    root: Path,
    argv: Sequence[str],
    *,
    priority: int,
    requested_by: str,
    log: Path | None = None,
    env: dict[str, str] | None = None,
    job_id: str | None = None,
) -> Job:
    """Queue `useq <argv>` for the executor, start one if needed, and return the job.

    *log* receives the worker's output; *env* is the environment it runs with
    (default: the executor's).
    """
    root = Path(root)
    table = jobs(root)
    if log is not None:
        log.parent.mkdir(parents=True, exist_ok=True)
    job = table.submit(
        "command",
        {"argv": list(argv), "cwd": os.getcwd()},
        exclusion=WRITE,
        priority=priority,
        requested_by=requested_by,
        code_version=_code_version(),
        launcher=launcher(root),
        logs=(str(log), str(log)) if log is not None else (None, None),
        job_id=job_id,
    )
    if env is not None:
        write_job_env(lock_dir(root), job.job_id, env)
    start(root)
    return job


def direct() -> bool:
    """Whether a command runs as it is, outside the queue."""
    return bool(os.environ.get(JOB_ENV) or os.environ.get(DIRECT_ENV))


def _waiting(job: Job, ahead: list[Job], held: bool) -> None:
    if held:
        print("useq: waiting for lake maintenance to finish", file=sys.stderr, flush=True)
    for other in ahead:
        command = " ".join(other.payload.get("argv") or [other.kind])
        print(
            f"useq: waiting for `useq {command}` ({other.state.value}, "
            f"from {other.requested_by or 'unknown'}, job {other.job_id[:8]})",
            file=sys.stderr,
            flush=True,
        )


@contextlib.contextmanager
def turn(root: Path, argv: Sequence[str], *, priority: int) -> Iterator[None]:
    """Run the body as `useq <argv>`'s job in the lake's queue, once it is its turn.

    Directly (no queue) inside a job and when :data:`DIRECT_ENV` is set. The
    body's exit code is reported by :func:`finish`.
    """
    if direct():
        yield
        return
    root = Path(root)
    with run_here(
        jobs(root),
        lock_dir(root),
        "command",
        {"argv": list(argv), "cwd": os.getcwd()},
        conflicts=lambda a, b: conflicts_between(a.exclusion, b.exclusion),
        blocked=USMarket(root).blocked,
        waiting=_waiting,
        exclusion=WRITE,
        priority=priority,
        requested_by="terminal",
        code_version=_code_version(),
    ) as job:
        previous = os.environ.get(JOB_ENV)
        os.environ[JOB_ENV] = job.job_id
        try:
            with batch_slot():
                yield
        finally:
            if previous is None:
                os.environ.pop(JOB_ENV, None)
            else:
                os.environ[JOB_ENV] = previous


def finish(root: Path, code: int) -> int:
    """Report *code* as the running job's outcome (when there is one); *code*."""
    job_id = os.environ.get(JOB_ENV)
    if job_id:
        jobs(Path(root)).report(job_id, {"exit_code": code})
    return code


def detach(root: Path, argv: Sequence[str], *, priority: int) -> int:
    """Hand `useq <argv>` to the lake's executor and return at once."""
    root = Path(root)
    job_id = secrets.token_hex(16)
    log = root / "logs" / "jobs" / f"{job_id}.log"
    submit(
        root,
        argv,
        priority=priority,
        requested_by="terminal",
        log=log,
        env=dict(os.environ),
        job_id=job_id,
    )
    print(f"queued `useq {' '.join(argv)}` as job {job_id[:8]}")
    print(f"  output   {log}")
    print("  `useq status` lists the queue")
    return 0


def _worker(root: Path, job_id: str) -> int:
    from usequity import cli
    from usequity.calendar import EASTERN
    from usequity.schedule import daily_network

    table = jobs(root)
    job = table.get(job_id)
    if job is None:
        logger.error("no job %s in %s", job_id, root)
        return 1
    scheduled = job.requested_by == "schedule" and job.payload.get("argv") == ["sync"]
    day = datetime.fromisoformat(job.created_at).astimezone(EASTERN).date() if scheduled else None
    with job_session(table, lock_dir(root), job_id), batch_slot(), daily_network.worker(day):
        code = cli.main(["--root", str(root), *job.payload.get("argv", [])])
        table.report(job_id, {"exit_code": code})
    return code


def _executor(root: Path, max_workers: int, idle_exit: float) -> int:
    from equitylake_core.files import raise_open_file_limit

    # Workers inherit this process's descriptor limit; launchd starts at 256.
    raise_open_file_limit()
    outcome = Executor(
        jobs(root),
        lock_dir(root),
        USMarket(root),
        code_version=_code_version(),
        max_workers=max_workers,
        idle_exit=idle_exit,
    ).run()
    logger.info("executor finished: %s", outcome)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m usequity.jobs")
    commands = parser.add_subparsers(dest="command", required=True)
    executor = commands.add_parser("executor", help="run the lake's queue until it is idle")
    executor.add_argument("--root", type=Path, required=True)
    executor.add_argument("--max-workers", type=int, default=2)
    executor.add_argument("--idle-exit", type=float, default=600.0)
    worker = commands.add_parser("worker", help="run one job (the executor starts these)")
    worker.add_argument("--root", type=Path, required=True)
    worker.add_argument("job")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(name)s[%(process)d] %(levelname)s %(message)s"
    )
    root = args.root.resolve()
    if args.command == "executor":
        return _executor(root, args.max_workers, args.idle_exit)
    return _worker(root, args.job)


if __name__ == "__main__":
    raise SystemExit(main())
