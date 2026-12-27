"""Each derived table's rule version moves with its code.

A rule's fingerprint is a digest of its modules' syntax trees without
docstrings. A changed fingerprint under the same version fails here: raise
the version in ``usequity.steps.derivations`` (the table is then rebuilt on
every lake) and regenerate the snapshot.

    python tests/arch/test_derivations.py > tests/arch/derivations.txt
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
from pathlib import Path

from usequity.steps.derivations import DERIVATIONS

SNAPSHOT = Path(__file__).with_name("derivations.txt")


def _tree(module: str) -> str:
    path = Path(importlib.util.find_spec(module).origin)
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if (
            isinstance(body, list)
            and body
            and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)
        ):
            node.body = body[1:] or [ast.Pass()]
        # Python 3.13+ omits empty list fields in ast.dump. Match that
        # representation on older interpreters without changing the snapshots.
        for field, value in ast.iter_fields(node):
            if isinstance(value, list) and not value:
                delattr(node, field)
    return ast.dump(tree, include_attributes=False)


def fingerprint(dataset: str) -> str:
    digest = hashlib.sha256()
    for module in DERIVATIONS[dataset].rules:
        digest.update(module.encode())
        digest.update(_tree(module).encode())
    return digest.hexdigest()[:16]


def current() -> list[str]:
    return [f"{name} v{d.version} {fingerprint(name)}" for name, d in sorted(DERIVATIONS.items())]


def test_a_changed_rule_raises_its_version():
    pinned = {line.split()[0]: line.split()[1:] for line in SNAPSHOT.read_text().splitlines()}
    for line in current():
        name, version, digest = line.split()
        assert name in pinned, f"{name} is new: regenerate derivations.txt"
        was_version, was_digest = pinned[name]
        if version == was_version:
            assert digest == was_digest, (
                f"{name}'s rule changed under {version}: raise its version in "
                "usequity.steps.derivations, then regenerate derivations.txt"
            )
        else:
            assert int(version[1:]) > int(was_version[1:]), f"{name}'s version went down"
            raise AssertionError(f"{name} is now {version}: regenerate derivations.txt")
    assert set(pinned) == set(DERIVATIONS), "a derivation was removed: regenerate derivations.txt"


def test_every_rule_module_exists_and_every_input_is_a_dataset():
    from usequity import REGISTRY

    names = set(REGISTRY.names())
    for name, derivation in DERIVATIONS.items():
        assert name in names
        assert derivation.inputs <= names and derivation.needs <= derivation.inputs
        for module in derivation.rules:
            assert importlib.util.find_spec(module) is not None, module


if __name__ == "__main__":
    print("\n".join(current()))
