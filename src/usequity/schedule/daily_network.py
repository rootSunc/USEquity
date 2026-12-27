"""Network readiness and bounded recovery for the scheduled daily update."""

from __future__ import annotations

import json
import logging
import os
import queue
import re
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from equitylake_core.files import write_json_atomic
from equitylake_core.lock import LockLevel, exclusive_lock

from usequity import access

HOSTS = {
    "alpaca": ("data.alpaca.markets",),
    "massive": ("api.massive.com",),
    "sec": ("www.sec.gov", "data.sec.gov"),
    "finra": ("api.finra.org", "cdn.finra.org"),
    "treasury": ("home.treasury.gov",),
}
PROBE_SECONDS = 5
GRACE = timedelta(minutes=5)
BACKOFF = (timedelta(minutes=10), timedelta(minutes=30))
_SCHEDULED: ContextVar[date | None] = ContextVar("scheduled_update", default=None)
_RESOLVER = re.compile(
    r"gaierror|nodename nor servname|name or service not known|temporary failure in name "
    r"resolution|getaddrinfo failed|no address associated with hostname|network is unreachable",
    re.IGNORECASE,
)
log = logging.getLogger(__name__)


def _asleep() -> bool:
    """A closed lid that requires sleep, excluding docked closed-display operation."""
    if sys.platform != "darwin":
        return False
    try:
        result = subprocess.run(
            ["/usr/sbin/ioreg", "-n", "IOPMrootDomain", "-r", "-d", "1"],
            capture_output=True,
            timeout=2,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return all(
        re.search(rb'"' + name + rb'"\s*=\s*Yes\b', result.stdout)
        for name in (b"AppleClamshellState", b"AppleClamshellCausesSleep")
    )


def _unresolved(hosts: set[str]) -> set[str]:
    """Bound the entire probe, including system resolvers that ignore socket timeouts."""
    results: queue.Queue[tuple[str, bool]] = queue.Queue()

    def check(host: str) -> None:
        try:
            ok = bool(socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM))
        except OSError:
            ok = False
        results.put((host, ok))

    deadline = time.monotonic() + PROBE_SECONDS
    missing = hosts.copy()
    for host in hosts:
        threading.Thread(target=check, args=(host,), daemon=True).start()
    for _ in hosts:
        try:
            host, ok = results.get(timeout=max(0, deadline - time.monotonic()))
        except queue.Empty:
            break
        if ok:
            missing.remove(host)
    return missing


def _read(path: Path) -> dict:
    try:
        state = json.loads(path.read_bytes())
    except FileNotFoundError:
        return {}
    if not isinstance(state, dict):
        raise ValueError("invalid daily schedule state")
    return state


def _lock(path: Path):
    return exclusive_lock(path.with_name(path.name + ".lock"), timeout=30, level=LockLevel.LEAF)


def _due(state: dict, key: str, now: datetime) -> bool:
    if state.get("update") != key:
        return state.get("update", "") < key
    retry = state.get("retry_at")
    return bool(retry and now >= datetime.fromisoformat(retry))


def claim(root: Path, path: Path, day: date, now: datetime) -> bool:
    """Defer before claiming. Recheck under the original lock after the network probe."""
    key = day.isoformat()
    now = now.astimezone(UTC)
    if not _due(_read(path), key, now):
        return False
    hosts = set()
    sleeping = False
    if (root / "catalog.sqlite").is_file():
        sleeping = _asleep()
        hosts = {host for role in access.assignments(root) for host in HOSTS.get(role.source, ())}
    failed = set() if sleeping else _unresolved(hosts)
    with _lock(path):
        state = _read(path)
        if not _due(state, key, now):
            return False
        pending = state.get("waiting", {})
        start = now if pending.get("day") != key else datetime.fromisoformat(pending["since"])
        # A single unavailable provider must not indefinitely block the others.
        if sleeping or (failed and (failed == hosts or now - start < GRACE)):
            wait = dict(day=key, since=start.isoformat(), lid=sleeping, unresolved=sorted(failed))
            if wait != pending:
                state["waiting"] = wait
                write_json_atomic(path, state)
                log.warning("Daily update deferred for %s: %s", key, "sleep" if sleeping else "DNS")
            return False
        attempt = state.get("attempt", 1) + 1 if state.get("update") == key else 1
        state.pop("waiting", None)
        state.pop("retry_at", None)
        state.update(update=key, attempt=attempt)
        write_json_atomic(path, state)
        return True


@contextmanager
def worker(day: date | None) -> Iterator[None]:
    """Keep the scheduled worker awake while it runs, without changing power settings."""
    if day is None:
        yield
        return
    token = _SCHEDULED.set(day)
    process = None
    try:
        if sys.platform == "darwin":
            try:
                process = subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())])
            except OSError:
                log.warning("Idle sleep prevention unavailable")
        yield
    finally:
        _SCHEDULED.reset(token)
        if process is not None:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def scheduled_day() -> date | None:
    """The claimed day in either a direct tick or its queued worker."""
    return _SCHEDULED.get()


def retry(path: Path, code: int, report, *, now: datetime | None = None) -> bool:
    """Return whether another attempt is pending for this scheduled run."""
    day = _SCHEDULED.get()
    if day is None or code == 0:
        return False
    if not any(_RESOLVER.search(msg) for msg in (*report.failures, *report.notes)):
        return False
    with _lock(path):
        state = _read(path)
        attempt = state.get("attempt", 1)
        if state.get("update") != day.isoformat() or attempt > len(BACKOFF):
            return False
        if "retry_at" in state:
            return True
        after = (now or datetime.now(UTC)).astimezone(UTC) + BACKOFF[attempt - 1]
        state["retry_at"] = after.isoformat()
        write_json_atomic(path, state)
        log.warning("Daily update failed on network access, next eligible tick %s", after)
        return True
