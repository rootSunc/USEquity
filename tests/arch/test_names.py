"""Every ``module.name`` the package reads from one of its own modules exists.

Ruff does not see a missing attribute of an imported module, and a code path
that runs only on a scheduled update (``corporate_actions.OVERLAP``, read only
once actions are stored) can carry one for days.
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

import usequity

SOURCE = Path(usequity.__file__).parent


def _imported_modules(tree: ast.Module, here: str) -> dict[str, str]:
    """Local name to the ``usequity`` module it is bound to, for each module import."""
    found: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("usequity"):
            for alias in node.names:
                full = f"{node.module}.{alias.name}"
                try:
                    importlib.import_module(full)
                except ImportError:
                    continue  # a function or a constant, not a module
                found[alias.asname or alias.name] = full
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("usequity") and alias.asname:
                    found[alias.asname] = alias.name
    return found


def test_every_attribute_read_from_an_own_module_exists():
    missing = []
    for path in sorted(SOURCE.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        modules = _imported_modules(tree, path.stem)
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id in modules
            ):
                module = importlib.import_module(modules[node.value.id])
                if not hasattr(module, node.attr):
                    where = f"{path.relative_to(SOURCE.parent)}:{node.lineno}"
                    missing.append(f"{where} {node.value.id}.{node.attr}")
    assert missing == []
