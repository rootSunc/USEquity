"""A research snapshot: datasets frozen with the receipts that cite them.

``freeze`` copies the lake at one snapshot and stores each cited read with
its receipt and its rows. ``replay`` opens that copy and reads again: the
same receipt must return the same rows, even after the live lake has moved on.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import polars as pl
from equitylake_core import research as core

from usequity import REGISTRY, USLake
from usequity.receipt import Receipt, load_with_receipt, read_inputs
from usequity.upgrade import holds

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
        dataset = str(item["dataset"])
        options = dict(item.get("options") or {})
        if "where" in options:
            raise ValueError("a research snapshot cannot replay a where expression")
        frame, receipt = load_with_receipt(lake, dataset, snapshot=snapshot, **options)
        receipts.append(_plain(receipt.as_dict()))
        results.append(frame)
        needed.append(dataset)
        needed.extend(read_inputs(lake, dataset, options))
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
    lake = USLake(core.lake_root(destination), REGISTRY)
    stored_reads = found.get("reads") or []
    receipts = found.get("receipts") or []
    if len(stored_reads) != len(receipts):
        raise ValueError(f"{destination}: receipts and stored reads do not match")
    replayed = []
    root = Path(destination)
    for receipt_data, stored in zip(receipts, stored_reads, strict=True):
        receipt = _receipt(receipt_data)
        options = dict(receipt.options)
        frame, again = load_with_receipt(
            lake, receipt.dataset, snapshot=receipt.snapshot, **options
        )
        kept = pl.read_parquet(root / stored["path"])
        if not frame.equals(kept):
            raise ValueError(
                f"{destination}: {receipt.dataset} reread with its receipt is not the stored rows"
            )
        if not again.same_rows(receipt):
            raise ValueError(
                f"{destination}: {receipt.dataset} receipt no longer names the same read"
            )
        replayed.append((frame, again))
    return replayed


def _plain(value: Any) -> Any:
    """JSON-ready values: dates and times as ISO text, the rest as they are."""
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if hasattr(value, "isoformat") and not isinstance(value, (str, bytes)):
        return value.isoformat()
    return value


def _receipt(value: Mapping[str, Any]) -> Receipt:
    return Receipt(
        snapshot=int(value["snapshot"]),
        dataset=str(value["dataset"]),
        options=dict(value.get("options") or {}),
        inputs=dict(value.get("inputs") or {}),
        rules={name: int(version) for name, version in dict(value.get("rules") or {}).items()},
        code=dict(value.get("code") or {}),
        macros=str(value.get("macros") or ""),
    )
