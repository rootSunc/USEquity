"""A research snapshot: datasets frozen with the receipts that cite them.

``freeze`` copies the lake at one snapshot and stores each cited read with
its receipt and its rows. ``replay`` opens that copy and reads again: the
same receipt must return the same rows, even after the live lake has moved on.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl
from equitylake_core import research as core

from usequity import REGISTRY, USLake
from usequity.contracts import RECEIPT_VERSION, macro_version
from usequity.maintenance.upgrade import holds
from usequity.query.receipt import Receipt, load_with_receipt
from usequity.steps.derivations import DERIVATIONS
from usequity.versions import running

__all__ = ["Frozen", "freeze", "replay"]

Frozen = core.Frozen


def freeze(
    lake: USLake,
    destination: str | Path,
    datasets: Sequence[str],
    *,
    reads: Sequence[Mapping[str, Any]] | None = None,
    snapshot: int | None = None,
) -> core.Frozen:
    """Copy *lake* at *snapshot* and store the cited reads.

    *reads* is a sequence of ``{"dataset": ..., "options": {...}}``. Without
    it, each named dataset is read with no extra options. Datasets a read
    depends on (identity, factors, the universe) are included in the freeze.
    """
    snapshot = lake.snapshot() if snapshot is None else int(snapshot)
    cited = list(reads) if reads is not None else [{"dataset": name} for name in datasets]
    if not cited:
        raise ValueError("at least one read is required")
    receipts: list[dict[str, Any]] = []
    results: list[pl.DataFrame] = []
    needed = list(datasets)
    for item in cited:
        if not isinstance(item, Mapping) or "dataset" not in item:
            raise ValueError("each research read needs a dataset")
        dataset = str(item["dataset"])
        extra = set(item) - {"dataset", "options"}
        if extra:
            raise ValueError(f"{dataset}: put read parameters {sorted(extra)} in options")
        options = _options(dataset, item.get("options"))
        frame, receipt = load_with_receipt(lake, dataset, snapshot=snapshot, **options)
        receipts.append(receipt.as_dict())
        results.append(frame)
        needed.append(dataset)
        needed.extend(receipt.inputs)
    return core.freeze(
        lake,
        destination,
        list(dict.fromkeys(needed)),
        snapshot=snapshot,
        receipts=receipts,
        results=results,
        holds=holds(lake.root),
        reason=f"research snapshot {Path(destination).name}",
    )


def replay(destination: str | Path) -> list[tuple[pl.DataFrame, Receipt]]:
    """Re-read every receipt in *destination*; each frame equals the stored rows."""
    found = core.verify(destination)
    stored_reads = found.get("reads") or []
    receipts = found.get("receipts") or []
    if len(stored_reads) != len(receipts):
        raise ValueError(f"{destination}: receipts and stored reads do not match")
    # Check every citation before executing any read with different semantics.
    code, macros = running(), macro_version()
    checked = [_receipt(item, found["snapshot"], code, macros) for item in receipts]
    lake = USLake(core.lake_root(destination), REGISTRY)
    replayed = []
    root = Path(destination)
    for receipt, stored in zip(checked, stored_reads, strict=True):
        frame, again = load_with_receipt(
            lake, receipt.dataset, snapshot=receipt.snapshot, **receipt.options
        )
        kept = pl.read_parquet(root / stored["path"])
        if frame.schema != kept.schema or not frame.equals(kept):
            raise ValueError(
                f"{destination}: {receipt.dataset} reread with its receipt is not the stored rows"
            )
        if not again.same_rows(receipt):
            raise ValueError(
                f"{destination}: {receipt.dataset} receipt no longer names the same read"
            )
        replayed.append((frame, again))
    return replayed


def _options(dataset: str, values: Any) -> dict[str, Any]:
    """Options that survive the JSON round trip, checked on both sides."""
    if values is None:
        return {}
    if not isinstance(values, Mapping):
        raise ValueError(f"{dataset}: read options must be a mapping")
    options = {}
    for key, value in values.items():
        if key == "where":
            if value is None:
                continue
            raise ValueError(f"{dataset}: a research snapshot cannot replay a where expression")
        if key == "snapshot":
            raise ValueError(f"{dataset}: set snapshot once on freeze, not per read")
        if key in ("columns", "symbols"):
            valid = isinstance(value, (tuple, list)) and all(isinstance(s, str) for s in value)
        elif key in ("start", "end", "as_of"):
            valid = isinstance(value, (date, str))
        elif key in ("adjust", "universe"):
            valid = isinstance(value, str)
        elif key == "sort":
            valid = isinstance(value, bool)
        else:
            raise ValueError(f"{dataset}: unsupported replay option {key!r}")
        if value is None:
            continue
        if not valid:
            raise ValueError(f"{dataset}: unsupported replay value for {key!r}")
        options[key] = value
    return options


def _receipt(value: Mapping[str, Any], snapshot: int, code: dict[str, str], macros: str) -> Receipt:
    dataset = str(value["dataset"])
    recorded = value.get("code") or {}
    version = value.get("version", 1)
    problem = None
    if version != RECEIPT_VERSION:
        problem = f"receipt version {version} (reader supports {RECEIPT_VERSION})"
    elif recorded != code:
        problem = f"package versions differ from {code}"
    elif value.get("macros") != macros:
        problem = "SQL macro version differs"
    elif dataset not in REGISTRY:
        problem = "dataset unavailable"
    if problem:
        raise ValueError(f"{dataset}: {problem}. Replay with the recorded environment {recorded}")
    if value.get("snapshot") != snapshot:
        raise ValueError(f"{dataset}: receipt snapshot differs from the frozen snapshot {snapshot}")
    options = _options(dataset, value.get("options"))
    inputs = dict(value.get("inputs") or {})
    rules = {name: DERIVATIONS[name].version for name in inputs if name in DERIVATIONS}
    if value.get("rules") != rules:
        raise ValueError(
            f"{dataset}: derivation rule versions differ. Replay with the recorded environment {recorded}"
        )
    return Receipt(snapshot, dataset, options, inputs, rules, code, macros, version)
