"""Which code is running: each package's version and the commit it was installed from.

A run records this when it starts, so a failure can be traced to the code
that had it. A package installed from git names its commit; one installed
from a checkout in editable mode names the checkout's commit, marked
``+edits`` when the checkout has uncommitted changes (they run too).
"""

from __future__ import annotations

import json
import subprocess
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path
from urllib.parse import unquote, urlparse

#: The packages a run names.
PACKAGES = ("usequity", "equitylake-core")


def _git(folder: Path, *arguments: str) -> str | None:
    try:
        done = subprocess.run(
            ["git", "-C", str(folder), *arguments],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout if done.returncode == 0 else None


def _checkout(folder: Path) -> str | None:
    head = _git(folder, "rev-parse", "HEAD")
    if not head:
        return None
    edits = _git(folder, "status", "--porcelain", "--untracked-files=no")
    return head.strip()[:12] + ("+edits" if edits else "")


def installed(name: str) -> str:
    """``<version>@<commit>``, or just the version when the source is not known."""
    try:
        found = distribution(name)
    except PackageNotFoundError:
        return "not installed"
    source = found.read_text("direct_url.json")
    commit = None
    if source:
        origin = json.loads(source)
        vcs = origin.get("vcs_info") or {}
        if vcs.get("commit_id"):
            commit = str(vcs["commit_id"])[:12]
        elif (origin.get("dir_info") or {}).get("editable"):
            commit = _checkout(Path(unquote(urlparse(origin["url"]).path)))
    return f"{found.version}@{commit}" if commit else found.version


def running() -> dict[str, str]:
    return {name: installed(name) for name in PACKAGES}


def editable(name: str = "usequity") -> Path | None:
    """The checkout *name* runs from in editable mode, if it does."""
    try:
        source = distribution(name).read_text("direct_url.json")
    except PackageNotFoundError:
        return None
    if not source:
        return None
    origin = json.loads(source)
    if not (origin.get("dir_info") or {}).get("editable"):
        return None
    return Path(unquote(urlparse(origin["url"]).path))
