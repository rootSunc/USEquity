"""What a read was made from, so that it can be named, compared and made again.

A receipt names the snapshot a read pinned, the revision of every dataset it
read at that snapshot (the dataset itself, and those its identity, adjustment,
universe or point-in-time rule reads), the rule version of each derived one,
the macro version of the SQL reads, and the code that read it. Two reads
with the same arguments and equal receipts (:meth:`Receipt.same_rows`)
return the same rows: the snapshot fixes the stored rows, the rule versions
what was derived from them, the macros what SQL returns, and the code what
``load`` does on top. A research result that keeps its receipt says exactly
which lake it came from.
"""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from typing import Any

import polars as pl
from equitylake_core.spec import Lookup

from usequity import USLake
from usequity.contracts import RECEIPT_VERSION, macro_version
from usequity.datasets import fundamentals
from usequity.query.adjust import normalize_adjust
from usequity.query.identity import ISSUER_INPUTS
from usequity.query.universe import INPUTS as UNIVERSE_INPUTS
from usequity.steps.derivations import DERIVATIONS
from usequity.versions import running

__all__ = ["Receipt", "load_with_receipt"]


@dataclass(frozen=True)
class Receipt:
    snapshot: int
    dataset: str
    #: Read arguments, including the complete expression fingerprint for filters.
    options: dict[str, Any]
    #: Each dataset read, by its revision at the snapshot (``None``: never written).
    inputs: dict[str, str | None]
    #: The rule version of each derived dataset among the inputs.
    rules: dict[str, int]
    #: The packages that read it, with the commit they came from.
    code: dict[str, str] = field(default_factory=running)
    #: Fingerprint of the SQL macros this market generates for adjusted,
    #: point-in-time and universe reads.
    macros: str = ""
    version: int = RECEIPT_VERSION

    def same_rows(self, other: Receipt) -> bool:
        """Whether *other* names a read that returns the same rows as this one."""
        if self.version != RECEIPT_VERSION or other.version != RECEIPT_VERSION:
            return False
        mine, theirs = self.as_dict(), other.as_dict()
        mine.pop("snapshot"), theirs.pop("snapshot")
        # Two snapshots that leave every input at the same revision hold the same rows.
        return mine == theirs

    def as_dict(self) -> dict[str, Any]:
        """The portable representation shared by comparisons and research snapshots."""
        data = asdict(self)
        for key, value in data["options"].items():
            if isinstance(value, datetime) and key in ("start", "end"):
                value = value.date()
            if isinstance(value, date):
                data["options"][key] = value.isoformat()
        return data


def read_inputs(lake: USLake, dataset: str, options: dict[str, Any]) -> list[str]:
    """The datasets a ``load`` of *dataset* with *options* reads."""
    spec = lake.registry[dataset]
    cutoff = options.get("as_of") is not None
    if dataset == "fundamentals" and cutoff:
        # The physical vintages are never used to calculate this answer.
        names = list(fundamentals.AS_OF_INPUTS)
    else:
        names = [dataset]
        # Core consults availability when collapsing versions even without a cutoff.
        if isinstance(spec.available, Lookup) and (cutoff or spec.fact):
            names.append(spec.available.dataset)
    if lake.by_security(dataset):
        names.append(lake.identity.dataset)
    if options.get("adjust") is not None:
        names.extend(lake.adjustment.inputs(options["adjust"]))
    if options.get("universe") is not None:
        names.extend(UNIVERSE_INPUTS[options["universe"]])
    if "cik" in spec.key and options.get("symbols") is not None:
        names.extend(ISSUER_INPUTS)
    return list(dict.fromkeys(names))


def _argument(value: Any) -> Any:
    if isinstance(value, pl.Expr):
        # Display text can abbreviate lists and lose the distinguishing values.
        return {"text": str(value), "sha256": hashlib.sha256(value.meta.serialize()).hexdigest()}
    if isinstance(value, (tuple, list)):
        return list(value)
    return value


def load_with_receipt(lake: USLake, dataset: str, **options: Any) -> tuple[pl.DataFrame, Receipt]:
    """``lake.load(dataset, **options)`` and the receipt that names it."""
    snapshot = options.pop("snapshot", None)
    snapshot = lake.snapshot() if snapshot is None else int(snapshot)
    if options.get("adjust") is not None:
        options = {**options, "adjust": normalize_adjust(options["adjust"])}
    frame = lake.load(dataset, snapshot=snapshot, **options)
    at: dict[str, str | None] = {}
    for row in lake.revisions():
        if row["snapshot"] is not None and row["snapshot"] <= snapshot:
            at[row["dataset"]] = row["revision_id"] or f"snapshot:{row['snapshot']}"
    names = read_inputs(lake, dataset, options)
    shown = {name: _argument(value) for name, value in sorted(options.items()) if value is not None}
    return frame, Receipt(
        snapshot,
        dataset,
        shown,
        {name: at.get(name) for name in names},
        {name: DERIVATIONS[name].version for name in names if name in DERIVATIONS},
        macros=macro_version(),
    )
