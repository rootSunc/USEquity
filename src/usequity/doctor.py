"""``usequity doctor``: whether this install and a lake are ready to run ``update``.

Each check reads; none writes to the lake or fetches data. A check is ``ok``,
``warn`` (works, but worth knowing) or ``fail`` (``update`` would not work);
``skip`` means it could not be asked, usually because an earlier check failed.
"""

from __future__ import annotations

import os
import platform
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import duckdb
from equitylake_core.extensions import CATALOG_EXTENSIONS

from usequity import access, config, open_lake, schedule, upgrade, versions
from usequity.roles import primary

#: The oldest Python this package supports.
MINIMUM_PYTHON = (3, 11)


@dataclass(frozen=True)
class Check:
    name: str
    #: ``ok``, ``warn``, ``fail`` or ``skip``.
    state: str
    detail: str


def _python() -> Check:
    found = platform.python_version()
    where = f"{found} on {sys.platform} ({sys.executable})"
    if sys.version_info[:2] < MINIMUM_PYTHON:
        needed = ".".join(map(str, MINIMUM_PYTHON))
        return Check("python", "fail", f"{where}; usequity needs {needed} or later")
    return Check("python", "ok", where)


def _packages() -> Check:
    found = versions.running()
    detail = ", ".join(f"{name} {version}" for name, version in found.items())
    missing = [name for name, version in found.items() if version == "not installed"]
    return Check("packages", "fail" if missing else "ok", detail)


def _extensions() -> Check:
    missing = []
    with duckdb.connect() as connection:
        connection.execute("SET autoinstall_known_extensions = false")
        for name in CATALOG_EXTENSIONS:
            try:
                connection.execute(f"LOAD {name}")
            except duckdb.Error:
                missing.append(name)
    if missing:
        return Check(
            "extensions",
            "warn",
            f"DuckDB {duckdb.__version__} has not cached {', '.join(missing)}; "
            "the first lake command downloads them",
        )
    return Check(
        "extensions", "ok", f"DuckDB {duckdb.__version__}: {', '.join(CATALOG_EXTENSIONS)}"
    )


def _config(root: Path) -> Check:
    credentials = config.credentials_path()
    config.read_toml(credentials)
    config.watchlist(root)
    config.sec_scope(root)
    used = [state.name for state in access.source_states(root) if state.used]
    stored = str(credentials) if credentials.is_file() else "none (environment only)"
    detail = f"credentials {stored}; sources used: {', '.join(used) or 'none'}"
    if config.LEGACY_SOURCES.is_file():
        return Check(
            "config", "warn", f"{detail}; {config.LEGACY_SOURCES} is no longer read, move its keys"
        )
    if primary(access.assignments(root), "daily_bars") is None:
        return Check(
            "config", "warn", f"{detail}; no source fills daily_bars (see `usequity sources`)"
        )
    return Check("config", "ok", detail)


def _lake(root: Path) -> Check:
    if not root.is_dir():
        return Check("lake", "fail", f"{root} does not exist: run `usequity init`")
    lake = open_lake(root)
    snapshot = lake.snapshot()
    if not os.access(lake.root, os.W_OK):
        return Check("lake", "fail", f"{lake.root} at snapshot {snapshot}, but not writable")
    return Check("lake", "ok", f"{lake.root} at snapshot {snapshot}")


def _format(root: Path) -> Check:
    pending = upgrade.owed(root)
    if pending:
        owed = ", ".join(migration.id for migration in pending)
        return Check("format", "fail", f"owes {owed}: run `usequity upgrade --apply`")
    return Check("format", "ok", "owes no migration")


def _schedule(root: Path) -> Check:
    if not schedule.supported():
        return Check("schedule", "skip", schedule.unsupported(root))
    job, loaded = schedule.installed(root)
    if not job.path.exists():
        return Check("schedule", "warn", "not scheduled: `usequity schedule install`")
    if not loaded:
        return Check("schedule", "fail", f"{job.path} is defined but not loaded")
    detail = f"{job.label} daily at {job.at}"
    ran = schedule.scheduled_command(job)
    if ran:
        detail += f", runs usequity {schedule.installed_from(ran[0]) or 'unknown'}"
    return Check("schedule", "ok", detail)


def _guarded(name: str, probe: Callable[[], Check]) -> Check:
    try:
        return probe()
    except Exception as exc:  # noqa: BLE001 - a doctor reports what broke, it does not stop
        return Check(name, "fail", f"{type(exc).__name__}: {exc}")


def checks(root: Path) -> list[Check]:
    """Every check, in order; those that need a lake are skipped when there is none."""
    found = [
        _guarded("python", _python),
        _guarded("packages", _packages),
        _guarded("extensions", _extensions),
        _guarded("config", lambda: _config(root)),
    ]
    lake = _guarded("lake", lambda: _lake(root))
    found.append(lake)
    if lake.state == "fail":
        found.append(Check("format", "skip", "no readable lake"))
        found.append(Check("schedule", "skip", "no readable lake"))
        return found
    found.append(_guarded("format", lambda: _format(root)))
    found.append(_guarded("schedule", lambda: _schedule(root)))
    return found
