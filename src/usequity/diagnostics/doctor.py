"""``useq doctor``: whether this install and a lake are ready to run ``update``.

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
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path

import duckdb
from equitylake_core.extensions import CATALOG_EXTENSIONS
from packaging.requirements import Requirement
from packaging.version import InvalidVersion, Version

from usequity import __version__, access, config, open_lake, schedule, versions
from usequity.maintenance import upgrade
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


def _declared_requirements(package: str = "usequity") -> dict[str, Requirement]:
    try:
        requires = distribution(package).requires or ()
    except PackageNotFoundError:
        return {}
    found: dict[str, Requirement] = {}
    for line in requires:
        req = Requirement(line)
        if req.marker and not req.marker.evaluate():
            continue
        found[req.name.lower()] = req
    return found


def _packages() -> Check:
    found = versions.running()
    detail = ", ".join(f"{name} {version}" for name, version in found.items())
    missing = [name for name, version in found.items() if version == "not installed"]
    if missing:
        return Check("packages", "fail", detail)
    mismatches: list[str] = []
    for name, req in _declared_requirements().items():
        raw = found.get(name)
        if not raw or not req.specifier:
            continue
        installed_version = raw.split("@", 1)[0]
        try:
            parsed = Version(installed_version)
        except InvalidVersion:
            continue
        if parsed not in req.specifier:
            mismatches.append(f"{name} {installed_version} does not satisfy {req.specifier}")
    if mismatches:
        return Check("packages", "fail", f"{detail}; {'; '.join(mismatches)}")
    installed_self = found.get("usequity", "").split("@", 1)[0]
    if installed_self and installed_self != __version__:
        return Check(
            "packages",
            "warn",
            f"{detail}; installed metadata {installed_self} differs from source {__version__}",
        )
    return Check("packages", "ok", detail)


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
        return Check("config", "warn", f"{detail}; no source fills daily_bars (see `useq sources`)")
    return Check("config", "ok", detail)


def _lake(root: Path) -> Check:
    if not root.is_dir():
        return Check("lake", "fail", f"{root} does not exist: run `useq init`")
    lake = open_lake(root)
    snapshot = lake.snapshot()
    if not os.access(lake.root, os.W_OK):
        return Check("lake", "fail", f"{lake.root} at snapshot {snapshot}, but not writable")
    return Check("lake", "ok", f"{lake.root} at snapshot {snapshot}")


def _format(root: Path) -> Check:
    pending = upgrade.owed(root)
    if pending:
        owed = ", ".join(migration.id for migration in pending)
        return Check("format", "fail", f"owes {owed}: run `useq upgrade --apply`")
    return Check("format", "ok", "owes no migration")


def _schedule(root: Path) -> Check:
    found = schedule.installed(root)
    if found is None:
        return Check("schedule", "warn", "not scheduled: `useq schedule install`")
    seen = found.observe()
    if seen["error"] or not (seen["active"] and seen.get("owned")):
        return Check("schedule", "fail", seen["error"] or f"{found.name} is defined but not active")
    detail = f"{found.name} daily from {schedule.scheduled_at(found) or '?'} New York"
    code = schedule.installed_versions(found)
    running = versions.running()
    detail += ", runs " + ", ".join(f"{name} {version}" for name, version in code.items())
    if "unknown" in code.values():
        return Check("schedule", "warn", f"{detail}; unable to confirm installed versions")
    if any(version != running.get(name) for name, version in code.items()):
        return Check("schedule", "warn", f"{detail}; differs from this CLI")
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
