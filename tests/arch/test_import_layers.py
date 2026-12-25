"""Check import direction and the boundaries between transport and datasets."""

from __future__ import annotations

import ast
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2] / "src" / "usequity"

RANKS: dict[str, int] = {
    # Helpers with no lake knowledge.
    "usequity.symbols": 0,
    "usequity.config": 0,
    # Which code is running.
    "usequity.versions": 0,
    # Pure frame joins. Not a market interface: it does not read a lake.
    "usequity.intervals": 0,
    "usequity.roles": 5,
    # One file per vendor: host, credentials, limits, paging.
    "usequity.sources": 10,
    # One directory per dataset: spec, each vendor's requests and parsing, pure derivations.
    "usequity.datasets": 20,
    # What a plugin declares, and finding the installed ones.
    "usequity.plugins": 25,
    # The four market interfaces.
    "usequity.identity": 30,
    "usequity.calendar": 30,
    "usequity.adjust": 30,
    "usequity.universe": 30,
    # The market assembled for the core: registry, roles, vendors.
    "usequity.market": 35,
    "usequity.access": 35,
    # When to fetch, which range, how to write; and what reports on it.
    "usequity.steps": 40,
    "usequity.repair": 40,
    "usequity.health": 40,
    "usequity.retention": 40,
    "usequity.upgrade": 40,
    "usequity.shared_names": 40,
    "usequity.daily_network": 40,
    "usequity.schedule": 40,
    # SQL views of a lake's datasets, and `useq check`'s checks over them.
    "usequity.sql": 40,
    # Kept answers of the last sessions, parsed again and compared with the published rows.
    "usequity.probes": 40,
    "usequity.readiness": 42,
    "usequity.sync_window": 42,
    "usequity.replay": 42,
    "usequity.quality": 42,
    "usequity.verify": 45,
    "usequity.sec_snapshot": 45,
    # What the interfaces decide and do, one implementation each.
    "usequity.services": 47,
    # Entry points.
    "usequity.ondemand": 50,
    "usequity": 50,
    "usequity.cli": 50,
    # What a read was made from: snapshot, input revisions, rule versions, code.
    "usequity.receipt": 50,
    # A research snapshot: datasets frozen with the receipts that cite them.
    "usequity.research": 50,
    # A small invented lake the examples can run on.
    "usequity.sample": 50,
    # Dataset contracts generated from each spec.py, with a schema version.
    "usequity.contracts": 50,
    # The lake's job queue: the executor, its workers, terminal commands' turns.
    "usequity.jobs": 50,
    # `useq serve`: the core's read-only console with this market's groups and reports.
    "usequity.console": 50,
    "usequity.operations": 50,
    # `useq mcp`: the lake as read-only tools for an agent; the protocol has no market in it.
    "usequity.mcp": 50,
    # Independent post-update reader and its optional timer.
    "usequity.monitor": 50,
    # Current prices from the vendors, asked now and never stored; the lake only enriches.
    "usequity.realtime": 50,
    # Checks an install and its lake for `useq doctor`.
    "usequity.doctor": 50,
}


def rank(module: str) -> int:
    parts = module.split(".")
    for end in range(len(parts), 1 if len(parts) > 1 else 0, -1):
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
                is_local = target.partition(".")[0] == "usequity"
                found.add(target if is_local and not _is_module(child) else child)
    return found


def test_imports_only_point_down():
    violations = []
    for path in sorted(PACKAGE_ROOT.rglob("*.py")):
        importer = module_name(path)
        importer_rank = rank(importer)
        for imported in sorted(imports(path)):
            if imported.partition(".")[0] == "usequity" and importer_rank < rank(imported):
                violations.append(f"{importer} -> {imported}")
    assert violations == [], (
        "these imports point up the layer stack (see RANKS); move the code or invert "
        "the dependency instead:\n  " + "\n  ".join(violations)
    )


def test_a_vendor_module_is_a_line_not_a_parser():
    offenders = []
    for path in sorted((PACKAGE_ROOT / "sources").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
                node.name == "parse"
                or node.name.startswith("parse_")
                or node.name.endswith("_request")
                or node.name.endswith("_requests")
            ):
                offenders.append(f"{path.name}:{node.name}")
    assert offenders == [], (
        "request building and parsing belong in datasets/<name>/<vendor>.py:\n  "
        + "\n  ".join(offenders)
    )


def test_dataset_requests_go_through_gather():
    direct_methods = {"fetch", "pages", "fetch_all", "walk"}
    # The windowed splits and dividends source reports progress while paging.
    driven_paging = PACKAGE_ROOT / "datasets" / "corporate_actions" / "massive.py"
    offenders = []
    for path in sorted(PACKAGE_ROOT.rglob("*.py")):
        if path.is_relative_to(PACKAGE_ROOT / "sources"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Attribute) or node.attr not in direct_methods:
                continue
            if not isinstance(node.value, ast.Name) or node.value.id != "fetcher":
                continue
            if path != driven_paging or node.attr != "pages":
                offenders.append(f"{path.relative_to(PACKAGE_ROOT)}:{node.lineno}")
    assert offenders == [], "call gather with the dataset source:\n  " + "\n  ".join(offenders)


def test_derivations_do_not_import_storage_or_transport():
    forbidden = {
        "duckdb",
        "equitylake_core.catalog",
        "equitylake_core.lake",
        "equitylake_core.raw",
        "equitylake_core.read",
        "equitylake_core.source",
        "equitylake_core.write",
        "usequity.sources",
    }
    offenders = [
        f"{path.relative_to(PACKAGE_ROOT)} -> {imported}"
        for path in sorted((PACKAGE_ROOT / "datasets").rglob("derive.py"))
        for imported in sorted(imports(path))
        if any(imported == name or imported.startswith(name + ".") for name in forbidden)
    ]
    assert offenders == [], "pass frames into the derivation:\n  " + "\n  ".join(offenders)
