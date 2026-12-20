"""Every third-party module the package imports is a declared dependency.

The scheduled run uses a pinned install with only the declared dependencies, so
an import that only the dev environment satisfies fails there and nowhere else.
"""

from __future__ import annotations

import ast
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
#: Import name of a distribution whose module is named differently.
MODULES = {"equitylake-core": "equitylake_core"}


def _declared() -> set[str]:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    names = {re.split(r"[\s<>=!~;\[]", spec, maxsplit=1)[0] for spec in project["dependencies"]}
    return {MODULES.get(name, name.replace("-", "_")) for name in names}


def test_imports_are_stdlib_the_package_or_declared():
    allowed = set(sys.stdlib_module_names) | {"usequity"} | _declared()
    found: dict[str, str] = {}
    for path in (ROOT / "src" / "usequity").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            else:
                continue
            for name in names:
                top = name.split(".")[0]
                if top not in allowed:
                    found.setdefault(top, str(path.relative_to(ROOT)))
    assert found == {}
