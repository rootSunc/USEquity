"""Identifiers that two lakes built from the same sources agree on.

A security with a share-class FIGI is called by it. Any other is called
``US`` and ten hexadecimal digits of a hash of what never changes about it:
the first ticker it traded under and the day that ticker started, or
``unknown`` when no source dates it. The identifier is a function of what
the sources say today, not of earlier builds, so a lake built from scratch
and one updated week after week give a security the same identifier.

When the sources change what they say (a FIGI arrives, changes or goes, or
history is filled in before a security's first ticker), the identifier
changes with them. The identifier a lake used before stays readable through
``security_aliases``: each old identifier names the security that holds its
intervals now.

Measured 2026-12-09 on a full-market lake: no two of 13,300 securities
without a FIGI share the key, and none changed key between the reference
lists of 11-25 and 12-08.
"""

from __future__ import annotations

import hashlib
from datetime import date

import polars as pl

#: A security without a share-class FIGI: ``US`` and ten hexadecimal digits.
PREFIX = "US"
DIGITS = 10
#: Why an identifier stopped being used.
REASONS = ("figi_gained", "figi_changed", "figi_lost", "key_changed", "id_rule")

_NEAR = date(1900, 1, 1)
_FAR = date(2100, 1, 1)
ALIASES_SCHEMA = {
    "alias": pl.String,
    "security_id": pl.String,
    "since": pl.Date,
    "reason": pl.String,
}


def mint(*parts: str | None) -> str:
    """``US`` and ten hexadecimal digits of the hash of *parts*."""
    text = "|".join("" if part is None else part for part in parts)
    return PREFIX + hashlib.sha256(text.encode()).hexdigest()[:DIGITS].upper()


def is_figi(security_id: str | None) -> bool:
    return bool(security_id) and security_id.startswith("BBG")


def keys(securities: pl.DataFrame, attributes: pl.DataFrame) -> dict[str, str]:
    """Each security's minted identifier, by its current identifier.

    Securities called by a FIGI are left out. The key is the first regular
    ticker interval (an unknown start first, then by symbol); where two
    securities share it, their type and exchange are added, then their
    latest ticker, then their order by latest ticker and delisting.
    """
    minted = securities.filter(~pl.col("security_id").str.starts_with("BBG"))
    if minted.is_empty():
        return {}
    regular = attributes.filter(pl.col("line").is_null() | (pl.col("line") != "when_issued"))
    first = (
        regular.filter(pl.col("security_id").is_in(minted["security_id"].implode()))
        .sort("security_id", pl.col("start_date").fill_null(_NEAR), "symbol")
        .group_by("security_id", maintain_order=True)
        .first()
        .select("security_id", first="symbol", start="start_date")
    )
    frame = minted.select("security_id", "asset_type", "exchange", "symbol", "delist_date").join(
        first, on="security_id", how="left"
    )
    rows = sorted(
        frame.iter_rows(named=True),
        key=lambda row: (row["symbol"] or "", row["delist_date"] or _FAR, row["security_id"]),
    )

    def base(row: dict) -> tuple:
        start = row["start"].isoformat() if row["start"] is not None else "unknown"
        return (row["first"] or row["symbol"], start)

    widen = (
        lambda row: base(row),
        lambda row: (*base(row), row["asset_type"], row["exchange"]),
        lambda row: (*base(row), row["asset_type"], row["exchange"], row["symbol"]),
    )
    found: dict[str, str] = {}
    pending = rows
    for level in widen:
        groups: dict[tuple, list[dict]] = {}
        for row in pending:
            groups.setdefault(level(row), []).append(row)
        pending = []
        for key, members in groups.items():
            if len(members) == 1:
                found[members[0]["security_id"]] = mint(*key)
            else:
                pending.extend(members)
    groups = {}
    for row in pending:
        groups.setdefault(widen[-1](row), []).append(row)
    for key, members in groups.items():
        for number, row in enumerate(members):
            found[row["security_id"]] = mint(*key, str(number))
    return found


def assign(
    securities: pl.DataFrame,
    attributes: pl.DataFrame,
    *,
    previous: pl.DataFrame | None = None,
    aliases: pl.DataFrame | None = None,
    today: date,
    reason: str | None = None,
) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    """``securities``, ``security_attributes`` and ``security_aliases`` with final identifiers.

    *previous* is the stored ``security_attributes``: an identifier it used
    that is no longer anyone's becomes an alias of the security holding the
    most of its intervals' days under the same tickers. *aliases* are the
    stored ones, carried over and pointed at the current identifier, or
    dropped when their security is gone and nothing holds its tickers. *reason*
    overrides the reason recorded for new aliases (a migration).
    """
    renamed = keys(securities, attributes)
    swap = pl.col("security_id").replace(renamed) if renamed else pl.col("security_id")
    securities = securities.with_columns(swap)
    attributes = attributes.with_columns(swap)
    current = set(securities["security_id"])
    new: dict[str, str] = {}
    if previous is not None and not previous.is_empty():
        new = _successors(previous, attributes, current)
    carried: dict[str, tuple[str, date, str]] = {}
    if aliases is not None and not aliases.is_empty():
        for row in aliases.iter_rows(named=True):
            carried[row["alias"]] = (row["security_id"], row["since"], row["reason"])
    for old, (holder, since, why) in list(carried.items()):
        if old in current:
            del carried[old]  # back in use: no longer an alias
        elif holder not in current and holder in new:
            carried[old] = (new[holder], since, why)
        elif holder not in current:
            # Its security left the sources with no successor: an alias names a
            # security that exists, so the old identifier now names nothing.
            del carried[old]
    for old, holder in new.items():
        carried[old] = (holder, today, reason or _reason(old, holder))
    carried = {old: entry for old, entry in carried.items() if old != entry[0]}
    table = pl.DataFrame(
        [
            {"alias": old, "security_id": holder, "since": since, "reason": why}
            for old, (holder, since, why) in sorted(carried.items())
        ],
        schema=ALIASES_SCHEMA,
    )
    return securities, attributes, table


def dated(aliases: pl.DataFrame, stored: pl.DataFrame | None) -> pl.DataFrame:
    """*aliases*, those already *stored* for the same security with their day and reason.

    A rebuild makes an identifier the dated evidence then replaces again, and
    would date its alias anew every week.
    """
    if stored is None or stored.is_empty():
        return aliases
    return (
        aliases.join(stored, on=["alias", "security_id"], how="left", suffix="_stored")
        .with_columns(
            since=pl.coalesce("since_stored", "since"),
            reason=pl.coalesce("reason_stored", "reason"),
        )
        .select(aliases.columns)
        .sort("alias")
    )


def _successors(
    previous: pl.DataFrame, attributes: pl.DataFrame, current: set[str]
) -> dict[str, str]:
    """Old identifier -> the current one holding the most of its ticker-days."""
    gone = previous.filter(~pl.col("security_id").is_in(list(current)))
    if gone.is_empty():
        return {}

    def span(frame: pl.DataFrame) -> pl.DataFrame:
        return frame.select(
            "symbol",
            "security_id",
            s=pl.col("start_date").fill_null(_NEAR),
            e=pl.col("end_date").fill_null(_FAR),
        )

    pairs = (
        span(gone)
        .join(span(attributes), on="symbol", suffix="_now")
        .with_columns(
            days=(pl.min_horizontal("e", "e_now") - pl.max_horizontal("s", "s_now")).dt.total_days()
        )
        .filter(pl.col("days") >= 0)
        .group_by("security_id", "security_id_now")
        .agg(pl.col("days").sum(), pl.col("e_now").max())
        .sort(
            ["security_id", "days", "e_now", "security_id_now"],
            descending=[False, True, True, False],
        )
        .group_by("security_id", maintain_order=True)
        .first()
    )
    return dict(pairs.select("security_id", "security_id_now").iter_rows())


def _reason(old: str, new: str) -> str:
    if is_figi(new):
        return "figi_changed" if is_figi(old) else "figi_gained"
    return "figi_lost" if is_figi(old) else "key_changed"


def resolve(aliases: pl.DataFrame, ids: list[str]) -> list[str]:
    """The current identifiers of *ids*: an alias becomes the security it names."""
    found = dict(aliases.select("alias", "security_id").iter_rows()) if aliases.height else {}
    return [found.get(item, item) for item in ids]
