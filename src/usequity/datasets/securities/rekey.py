"""From the lake's own identifiers (``US`` and seven digits) to hashed ones, without a source.

Every stored security without a share-class FIGI gets the identifier
:func:`~usequity.datasets.securities.ids.keys` gives it from the stored
intervals: the same one the next weekly rebuild gives it. The old identifier
becomes an ``id_rule`` alias. The derived tables that store identifiers
(``security_events``, ``shares_outstanding``) are rewritten with the new ones
in the same commit, so no read sees the two mixed.
"""

from __future__ import annotations

from datetime import UTC, datetime

import polars as pl
from equitylake_core.lake import Lake

from usequity.datasets.securities import ids
from usequity.datasets.securities.spec import ALIASES, ATTRIBUTES, SECURITIES

MIGRATION = "security-ids"
#: The identifiers this migration replaces.
OLD_ID = r"^US\d{7}$"
#: Derived tables and the columns of theirs that hold an identifier.
DERIVED = {"security_events": ("security_id", "successor"), "shares_outstanding": ("security_id",)}


def owes_ids(lake: Lake) -> bool:
    """Whether some stored security still has a lake-only identifier."""
    with lake.catalog() as catalog:
        if not catalog.has_table(SECURITIES.name):
            return False
        found = catalog.execute(
            f"SELECT count(*) FROM {SECURITIES.name} WHERE regexp_matches(security_id, '{OLD_ID}')"
        ).fetchone()
    return bool(found and found[0])


def migrate(lake: Lake, *, apply: bool) -> dict[str, int]:
    """Rename every lake-only identifier to its hashed one, in one write."""
    securities = Lake.load(lake, SECURITIES.name)
    attributes = Lake.load(lake, ATTRIBUTES.name)
    renamed = ids.keys(securities, attributes)
    renamed = {old: new for old, new in renamed.items() if old != new}
    today = datetime.now(UTC).date()
    stored = Lake.load(lake, ALIASES.name) if lake.revisions(ALIASES.name) else None
    securities, attributes, aliases = ids.assign(
        securities, attributes, previous=None, aliases=stored, today=today
    )
    made = pl.DataFrame(
        [
            {"alias": old, "security_id": new, "since": today, "reason": "id_rule"}
            for old, new in sorted(renamed.items())
        ],
        schema=ids.ALIASES_SCHEMA,
    )
    aliases = pl.concat([aliases.filter(~pl.col("alias").is_in(made["alias"].implode())), made])
    report = {
        "affected": len(renamed),
        "securities": securities.height,
        "minted": int(securities["security_id"].str.starts_with(ids.PREFIX).sum()),
        "aliases": aliases.height,
    }
    rewritten: dict[str, pl.DataFrame] = {}
    for name, columns in DERIVED.items():
        if not lake.revisions(name):
            continue
        frame = Lake.load(lake, name)
        frame = frame.with_columns(pl.col(column).replace(renamed) for column in columns)
        rewritten[name] = frame
        report[f"{name}_rows"] = frame.height
    if apply:
        with lake.write(MIGRATION) as write:
            if write.replace(SECURITIES.name, securities) != securities.height:
                raise ValueError("securities: renamed rows were rejected")
            if write.replace(ATTRIBUTES.name, attributes) != attributes.height:
                raise ValueError("security_attributes: renamed intervals were rejected")
            write.replace(ALIASES.name, aliases)
            for name, frame in rewritten.items():
                if write.replace(name, frame) != frame.height:
                    raise ValueError(f"{name}: renamed rows were rejected")
            write.commit(message="lake-only security identifiers become hashed ones")
    return report
