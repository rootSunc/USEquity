"""Dataset contracts generated from each ``spec.py``, with a schema version.

A contract names every dataset's columns, key and read semantics. The
committed file ``contracts/v{package}.json`` is that document for this
package version. Changing a column, a key, or how a read is interpreted
raises the dataset's ``schema_version`` and records how to migrate or
rebuild.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from equitylake_core.spec import DatasetSpec, Lookup

from usequity import REGISTRY, __version__
from usequity.sql import macro_statements
from usequity.steps.derivations import DERIVATIONS
from usequity.universe import LIQUID, LISTED_COMMON, LISTED_ETF, MARKET_CAP

__all__ = [
    "FORMAT",
    "FORMAT_VERSION",
    "build",
    "committed",
    "dump",
    "macro_version",
    "path_for",
]

FORMAT = "usequity-contract"
FORMAT_VERSION = 1

#: Repository root: ``src/usequity/contracts.py`` → two parents up from ``src``.
_ROOT = Path(__file__).resolve().parents[2]


def path_for(version: str | None = None) -> Path:
    """The committed contract file for *version* (this package when omitted)."""
    return _ROOT / "contracts" / f"v{version or __version__}.json"


def macro_version() -> str:
    """A fingerprint of the SQL macros this market generates."""
    payload = "\n".join(macro_statements(REGISTRY)).encode()
    return hashlib.sha256(payload).hexdigest()


def build() -> dict[str, Any]:
    """The contract document of the registry as it stands."""
    datasets = {name: _dataset(REGISTRY[name]) for name in sorted(REGISTRY.names())}
    return {
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "package_version": __version__,
        "macro_version": macro_version(),
        "reads": {
            "adjust": ["hfq", "qfq", "total_return"],
            "as_of": "available",
            "universe": [LISTED_COMMON, LISTED_ETF, LIQUID, MARKET_CAP],
        },
        "datasets": datasets,
    }


def dump(document: Mapping[str, Any] | None = None) -> str:
    """Stable JSON of *document* (the live contract when omitted)."""
    return json.dumps(document or build(), indent=2, sort_keys=True) + "\n"


def committed(version: str | None = None) -> dict[str, Any]:
    """The contract committed for *version*."""
    return json.loads(path_for(version).read_text(encoding="utf-8"))


def _dataset(spec: DatasetSpec) -> dict[str, Any]:
    derived = DERIVATIONS.get(spec.name)
    return {
        "schema_version": spec.schema_version,
        "contract_fingerprint": spec.contract_fingerprint,
        "columns": dict(spec.columns),
        "key": list(spec.key),
        "time": spec.time,
        "partition": spec.partition,
        "sort": list(spec.sort),
        "order": list(spec.order),
        "unique": spec.unique,
        "available": _available(spec.available),
        "fact": list(spec.fact),
        "prices": list(spec.prices),
        "interval": _interval(spec),
        "rules": [{"name": rule.name, "ok": rule.ok} for rule in spec.rules],
        "rule_version": None if derived is None else derived.version,
    }


def _available(value: str | Lookup | None) -> str | dict[str, Any] | None:
    if value is None or isinstance(value, str):
        return value
    return {"dataset": value.dataset, "on": list(value.on), "column": value.column}


def _interval(spec: DatasetSpec) -> dict[str, Any] | None:
    span = spec.interval
    if span is None:
        return None
    return {"start": span.start, "end": span.end, "over": list(span.over)}
