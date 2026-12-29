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
from importlib.resources import files
from pathlib import Path
from typing import Any

from equitylake_core.spec import DatasetSpec, Lookup
from packaging.version import Version

from usequity import REGISTRY, __version__
from usequity.datasets import fundamentals
from usequity.query.adjust import SplitAdjustment
from usequity.query.identity import ISSUER_INPUTS
from usequity.query.sql import macro_statements
from usequity.query.universe import (
    CAP_AGE,
    CAP_COUNT,
    LIQUID,
    LIQUID_COMMON,
    LIQUID_COUNT,
    LISTED_COMMON,
    LISTED_ETF,
    MARKET_CAP,
    TRAILING,
)
from usequity.query.universe import INPUTS as UNIVERSE_INPUTS
from usequity.steps.derivations import DERIVATIONS

__all__ = [
    "FORMAT",
    "FORMAT_VERSION",
    "RECEIPT_VERSION",
    "build",
    "committed",
    "dump",
    "macro_version",
    "path_for",
    "previous",
    "validate_change",
]

FORMAT = "usequity-contract"
FORMAT_VERSION = 1
RECEIPT_VERSION = 2
READ_VERSION = 6


def _filename(version: str | None) -> str:
    name = __version__ if version is None else version
    Version(name)  # Reject anything other than a version component.
    return f"v{name}.json"


def path_for(version: str | None = None) -> Path:
    """The contract on disk, in an installed wheel or in a source checkout."""
    folder = Path(__file__).with_name("_contracts")
    if not folder.is_dir():
        folder = Path(__file__).resolve().parents[2] / "contracts"
    return folder / _filename(version)


def previous(folder: Path, version: str) -> dict[str, Any] | None:
    """Highest strictly earlier release. A newer file can coexist on a maintenance branch."""
    current = Version(version)
    candidates = {Version(p.stem[1:]): p for p in folder.glob("v*.json")}
    prior = max((v for v in candidates if v < current), default=None)
    if prior is None:
        return None
    return json.loads(candidates[prior].read_text(encoding="utf-8"))


def validate_change(old: dict, new: dict) -> set[str]:
    """Reject unversioned changes and return the names of required migration notes."""
    changed = set()
    for name, before in old["datasets"].items():
        after = new["datasets"].get(name)
        if after is None:
            raise ValueError(f"{name}: removed dataset needs an explicit migration")
        if after != before:
            if after["schema_version"] <= before["schema_version"]:
                raise ValueError(f"{name}: raise schema_version for a changed dataset contract")
            changed.add(name)
    old_reads, new_reads = old["reads"], new["reads"]
    if old_reads != new_reads or old["macro_version"] != new["macro_version"]:
        if new_reads.get("version", 1) <= old_reads.get("version", 1):
            raise ValueError("raise reads.version for changed read semantics or SQL macros")
        changed.add("receipts")
    return changed


def macro_version() -> str:
    """A fingerprint of the SQL macros this market generates."""
    payload = "\n".join(macro_statements(REGISTRY)).encode()
    return hashlib.sha256(payload).hexdigest()


def build() -> dict[str, Any]:
    """The contract document of the registry as it stands."""
    datasets = {name: _dataset(REGISTRY[name]) for name in sorted(REGISTRY.names())}
    adjustments = ["hfq", "qfq", "total_return", "split_only"]
    return {
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "package_version": __version__,
        "macro_version": macro_version(),
        "reads": {
            "version": READ_VERSION,
            "adjust": adjustments,
            "receipt_version": RECEIPT_VERSION,
            "inputs": {
                "availability_lookup": "as_of_or_fact_collapse",
                "issuer_symbols": list(ISSUER_INPUTS),
                "fundamentals_as_of": list(fundamentals.AS_OF_INPUTS),
                "universe": {k: list(v) for k, v in UNIVERSE_INPUTS.items()},
                "adjust": {m: list(SplitAdjustment().inputs(m)) for m in adjustments},
            },
            "as_of": "available",
            "macro_indicators": {"as_of": "unsupported", "end": "observation_date"},
            "universe": [LISTED_COMMON, LISTED_ETF, LIQUID, LIQUID_COMMON, MARKET_CAP],
            "market_cap": {
                "count": CAP_COUNT,
                "max_filing_age_days": CAP_AGE,
                "known_before": "selection_day_after_filing_and_verified_acceptance_eastern",
                "share_basis": "as_of_date_or_filed",
                "share_counts": "over_shares_per_security_without_unit_error_or_ads_ratio_unknown",
                "share_units": "divide_by_recorded_share_factors_after_basis_through_previous_close",
                "group_by": "security_id",
                "tie_break": "selection_day_symbol",
            },
            "liquid": {
                "version": 2,
                "previous_sessions": TRAILING,
                "count": LIQUID_COUNT,
                "group_by": "security_id",
                "line": "regular",
                "tie_break": "selection_day_symbol",
                "untracked": "isolated_symbol",
            },
        },
        "datasets": datasets,
    }


def dump(document: Mapping[str, Any] | None = None) -> str:
    """Stable JSON of *document* (the live contract when omitted)."""
    return json.dumps(document or build(), indent=2, sort_keys=True) + "\n"


def committed(version: str | None = None) -> dict[str, Any]:
    """The contract committed for *version*."""
    resource = files("usequity").joinpath("_contracts", _filename(version))
    if resource.is_file():
        return json.loads(resource.read_text(encoding="utf-8"))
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
