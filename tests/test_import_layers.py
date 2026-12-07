"""Imports may only point down the layer stack, a ratchet over today's violations.

The layers are code-free helpers, vendor lines (``sources``), datasets (spec, request
and parse per vendor, pure derivations), the four market interfaces, the
assembled market, the steps that run it, and the entry points. Every module
gets a rank (``RANKS``, longest prefix wins); importing a module of a higher
rank is a violation, at module level or inside a function alike.

``import_layer_baseline.txt`` lists the violations that existed when the rule
came in, one ``importer -> imported`` pair per line. The test fails on a pair
not listed (a new upward import) and on a listed pair that no longer occurs,
so the file only shrinks. CNEquity keeps the same rule in its own
``tests/unit/test_import_layers.py``.

Regenerate the file only after a deliberate change to ``RANKS``::

    uv run python tests/test_import_layers.py > tests/import_layer_baseline.txt
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[1] / "src" / "usequity"
BASELINE = Path(__file__).with_name("import_layer_baseline.txt")

RANKS: dict[str, int] = {
    # Helpers with no lake knowledge.
    "usequity.symbols": 0,
    "usequity.config": 0,
    # Which code is running.
    "usequity.versions": 0,
    # Pure frame joins. Not a market interface: it does not read a lake.
    "usequity.intervals": 0,
    # Market-free; moves into the core (design §9.2, K3).
    "usequity.roles": 5,
    # One file per vendor: host, credentials, limits, paging.
    "usequity.sources": 10,
    # One directory per dataset: spec, each vendor's requests and parsing, pure derivations.
    "usequity.datasets": 20,
    # The four market interfaces.
    "usequity.identity": 30,
    "usequity.calendar": 30,
    "usequity.adjust": 30,
    "usequity.universe": 30,
    # The market assembled for the core: registry, roles, vendors.
    "usequity.market": 35,
    # Which vendors this lake may ask and who fills each role; moves into the core (K3).
    "usequity.access": 35,
    # When to fetch, which range, how to write; and what reports on it.
    "usequity.steps": 40,
    "usequity.repair": 40,
    "usequity.health": 40,
    "usequity.retention": 40,
    "usequity.upgrade": 40,
    "usequity.schedule": 40,
    # Entry points.
    "usequity": 50,
    "usequity.cli": 50,
    # Checks an install and its lake for `usequity doctor`.
    "usequity.doctor": 50,
}


def rank(module: str) -> int:
    parts = module.split(".")
    for end in range(len(parts), 0, -1):
        found = RANKS.get(".".join(parts[:end]))
        if found is not None:
            return found
    raise KeyError(f"no layer rank for {module}; add it to RANKS")


def module_name(path: Path) -> str:
    parts = list(path.relative_to(PACKAGE_ROOT.parent).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _is_module(name: str) -> bool:
    relative = Path(*name.split("."))
    root = PACKAGE_ROOT.parent
    return (root / relative).with_suffix(".py").is_file() or (
        root / relative / "__init__.py"
    ).is_file()


def imports(path: Path) -> set[str]:
    """The ``usequity`` modules *path* imports; ``from a import b`` counts as ``a.b`` if it is one."""
    module = module_name(path)
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = module.split(".")
                if path.name != "__init__.py":
                    base = base[:-1]
                base = base[: len(base) - (node.level - 1)]
                target = ".".join([*base, node.module] if node.module else base)
            else:
                target = node.module or ""
            for alias in node.names:
                child = f"{target}.{alias.name}"
                found.add(child if _is_module(child) else target)
    return {name for name in found if name == "usequity" or name.startswith("usequity.")}


def violations() -> set[str]:
    found: set[str] = set()
    for path in sorted(PACKAGE_ROOT.rglob("*.py")):
        importer = module_name(path)
        for imported in imports(path):
            if rank(importer) < rank(imported):
                found.add(f"{importer} -> {imported}")
    return found


def baseline() -> set[str]:
    lines = BASELINE.read_text(encoding="utf-8").splitlines()
    return {line.strip() for line in lines if line.strip() and not line.startswith("#")}


def test_every_module_has_a_layer():
    for path in PACKAGE_ROOT.rglob("*.py"):
        rank(module_name(path))


def test_no_new_upward_imports():
    new = sorted(violations() - baseline())
    assert new == [], (
        "these imports point up the layer stack (see RANKS); move the code or invert "
        "the dependency instead:\n  " + "\n  ".join(new)
    )


def test_a_vendor_module_is_a_line_not_a_parser():
    """A vendor builds no request and parses nothing; a dataset does (design U3)."""
    offenders = []
    for path in sorted((PACKAGE_ROOT / "sources").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and (
                node.name.startswith("parse_")
                or node.name.endswith("_request")
                or node.name.endswith("_requests")
            ):
                offenders.append(f"{path.name}:{node.name}")
    assert offenders == [], (
        "request building and parsing belong in datasets/<name>/<vendor>.py:\n  "
        + "\n  ".join(offenders)
    )


def test_the_baseline_only_shrinks():
    gone = sorted(baseline() - violations())
    assert gone == [], (
        f"these violations no longer occur; delete them from {BASELINE.name}:\n  "
        + "\n  ".join(gone)
    )


if __name__ == "__main__":
    sys.stdout.write("# importer -> imported pairs that point up the layer stack\n")
    for line in sorted(violations()):
        sys.stdout.write(line + "\n")
