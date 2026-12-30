"""USEquity may use only the names EquityLake Core lists in ``__all__``.

A name the core leaves out of ``__all__`` is internal and may change in any
release. The plugin packages under ``plugins/`` are checked with the market
package, because they import the same engine.
"""

from __future__ import annotations

import ast
import importlib
import importlib.util
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PACKAGE_ROOTS = (
    ROOT / "src" / "usequity",
    ROOT / "plugins" / "yahoo" / "src",
    ROOT / "plugins" / "openbb" / "src",
)

# These public APIs were introduced in 0.5. Only the exact optional imports
# have fallbacks on 0.4. Candidate wheel checks verify their actual exports.
OPTIONAL_IN_04 = {
    ("equitylake_core.app.batch", "batch_slot"),
    ("equitylake_core.release", "build_release"),
    ("equitylake_core.release", "publish_release"),
    ("equitylake_core.release", "stable_lake_id"),
}


def _is_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except ModuleNotFoundError:
        return False


def _core_names_used(path: Path) -> set[tuple[str, str]]:
    """``(core module, name)`` pairs *path* uses."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    used: set[tuple[str, str]] = set()
    modules: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and not node.level and node.module:
            if node.module.split(".")[0] != "equitylake_core":
                continue
            for alias in node.names:
                if _is_module(f"{node.module}.{alias.name}"):
                    modules[alias.asname or alias.name] = f"{node.module}.{alias.name}"
                else:
                    used.add((node.module, alias.name))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] == "equitylake_core" and alias.asname:
                    modules[alias.asname] = alias.name
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            module = modules.get(node.value.id)
            if module is not None and not _is_module(f"{module}.{node.attr}"):
                used.add((module, node.attr))
    return used


def test_the_market_uses_only_the_core_public_api():
    offenders = []
    core04 = version("equitylake-core").startswith("0.4.")
    for root in PACKAGE_ROOTS:
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*.py")):
            for module, name in sorted(_core_names_used(path)):
                if core04 and (module, name) in OPTIONAL_IN_04 and not _is_module(module):
                    continue
                if name not in getattr(importlib.import_module(module), "__all__", ()):
                    offenders.append(f"{path.relative_to(ROOT)}: {module}.{name}")
    assert not offenders, (
        "these use core names outside its public API; use a public one, or make the "
        "name public in the core:\n  " + "\n  ".join(offenders)
    )
