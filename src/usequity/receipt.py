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

from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from typing import Any

import polars as pl

from usequity import USLake
from usequity.contracts import macro_version
from usequity.steps.derivations import DERIVATIONS
from usequity.universe import LIQUID, MARKET_CAP
from usequity.versions import running

__all__ = ["Receipt", "load_with_receipt"]


@dataclass(frozen=True)
class Receipt:
    snapshot: int
    dataset: str
    #: The read's arguments, as given (an expression by its text).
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

    def same_rows(self, other: Receipt) -> bool:
        """Whether *other* names a read that returns the same rows as this one."""
        mine, theirs = asdict(self), asdict(other)
        mine.pop("snapshot"), theirs.pop("snapshot")
        # Two snapshots that leave every input at the same revision hold the same rows.
        return mine == theirs

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def read_inputs(lake: USLake, dataset: str, options: dict[str, Any]) -> list[str]:
    """The datasets a ``load`` of *dataset* with *options* reads."""
    spec = lake.registry[dataset]
    names = [dataset]
    if lake.by_security(dataset):
        names.append("security_attributes")
    if options.get("adjust") is not None:
        names += ["adj_factors", "security_attributes"]
    universe = options.get("universe")
    if universe is not None:
        names += ["securities", "security_attributes"]
        if universe in (LIQUID, MARKET_CAP):
            names += ["trading_calendar", "daily_bars"]
        if universe == MARKET_CAP:
            names.append("shares_outstanding")
    if "cik" in spec.key:
        if options.get("symbols") is not None:
            names += ["security_attributes", "securities", "issuers"]
        if spec.available is not None and options.get("as_of") is not None:
            names.append("filings")
    if dataset == "fundamentals" and _moment(options.get("as_of")):
        names.append("financial_facts")
    return list(dict.fromkeys(names))


def _moment(value) -> bool:
    """Whether *value* is an acceptance moment, which rebuilds fundamentals from facts."""
    if isinstance(value, datetime):
        return True
    if isinstance(value, date) or value is None:
        return False
    text = str(value)
    return "T" in text or " " in text


def load_with_receipt(lake: USLake, dataset: str, **options: Any) -> tuple[pl.DataFrame, Receipt]:
    """``lake.load(dataset, **options)`` and the receipt that names it."""
    snapshot = options.pop("snapshot", None)
    snapshot = lake.snapshot() if snapshot is None else int(snapshot)
    frame = lake.load(dataset, snapshot=snapshot, **options)
    at: dict[str, str | None] = {}
    for row in lake.revisions():
        if row["snapshot"] is not None and row["snapshot"] <= snapshot:
            at[row["dataset"]] = row["revision_id"] or f"snapshot:{row['snapshot']}"
    names = read_inputs(lake, dataset, options)
    shown = {
        name: (str(value) if isinstance(value, pl.Expr) else value)
        for name, value in sorted(options.items())
        if value is not None
    }
    return frame, Receipt(
        snapshot,
        dataset,
        shown,
        {name: at.get(name) for name in names},
        {name: DERIVATIONS[name].version for name in names if name in DERIVATIONS},
        macros=macro_version(),
    )
