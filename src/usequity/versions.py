"""Which code is running: each package's version and the commit it was installed from.

A run records this when it starts, so a failure can be traced to the code that
had it. The rule (git commit, or an editable checkout's commit marked
``+edits``) is the core's (`equitylake_core.app.install.installed`).
"""

from __future__ import annotations

from equitylake_core.app.install import editable, installed

__all__ = ["PACKAGES", "editable", "installed", "running"]

#: The packages a run names.
PACKAGES = ("usequity", "equitylake-core")


def running() -> dict[str, str]:
    return {name: installed(name) for name in PACKAGES}
