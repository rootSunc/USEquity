"""Which vendor fills which role for a dataset, in this lake, with these credentials.

A dataset declares its roles (:class:`Use`): one ``primary`` that its rows
come from, and optional roles that make them better (``verify``: a second
opinion; ``supplement``: events the primary does not have). Each role names
the vendors that can fill it, in order of preference, and says what is lost
when none can.

The first usable candidate fills a role. A lake chooses otherwise in its
``lake.toml``::

    [datasets.daily_bars]
    verify = false          # leave the role empty
    # primary = "alpaca"    # or name one of the role's candidates
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

Role = Literal["primary", "verify", "supplement"]


class RoleError(ValueError):
    """A lake's settings name a role or a vendor that does not fit the dataset."""


@dataclass(frozen=True)
class Use:
    """One role a dataset has for vendors."""

    role: Role
    #: Vendors that can fill it, preferred first.
    candidates: tuple[str, ...]
    #: What the role brings, in a few words.
    gives: str
    #: What is lost when no candidate fills it.
    without: str
    #: For a role other than primary: the primaries it works with (``None``: any).
    with_primary: tuple[str, ...] | None = None


@dataclass(frozen=True)
class Assignment:
    """One role of one dataset, and who fills it in this lake."""

    dataset: str
    use: Use
    #: The vendor filling it, or ``None``.
    source: str | None
    #: Why this vendor, or why none.
    reason: str


def resolve(
    roles: Mapping[str, tuple[Use, ...]],
    usable: Mapping[str, str],
    settings: Mapping,
) -> list[Assignment]:
    """Fill every role of every dataset.

    *usable* maps each vendor that may be asked to ``""`` and each that may
    not to the reason; *settings* is the lake's ``lake.toml``.
    """
    chosen = settings.get("datasets") or {}
    unknown = sorted(set(chosen) - set(roles))
    if unknown:
        raise RoleError(f"lake.toml names no dataset with sources: {', '.join(unknown)}")
    found: list[Assignment] = []
    for dataset, uses in roles.items():
        wanted = chosen.get(dataset) or {}
        declared = {use.role for use in uses}
        extra = sorted(set(wanted) - declared)
        if extra:
            raise RoleError(f"lake.toml: {dataset} has no role {', '.join(extra)}")
        for use in uses:
            lead = next(
                (
                    item.source
                    for item in found
                    if item.dataset == dataset and item.use.role == "primary"
                ),
                None,
            )
            pick = wanted.get(use.role)
            if pick is False:
                found.append(Assignment(dataset, use, None, "left empty in lake.toml"))
                continue
            if pick is not None:
                if pick not in use.candidates:
                    raise RoleError(
                        f"lake.toml: {dataset} {use.role} = {pick!r}, "
                        f"but only {', '.join(use.candidates)} can fill it"
                    )
                candidates, by = (pick,), "named in lake.toml"
            else:
                candidates, by = use.candidates, "first usable candidate"
            if use.role != "primary" and (
                lead is None or (use.with_primary is not None and lead not in use.with_primary)
            ):
                found.append(
                    Assignment(
                        dataset,
                        use,
                        None,
                        f"no use without its primary ({lead or 'none'})",
                    )
                )
                continue
            source = next((name for name in candidates if usable.get(name) == ""), None)
            if source is not None:
                found.append(Assignment(dataset, use, source, by))
                continue
            reasons = "; ".join(f"{name}: {usable.get(name, 'unknown')}" for name in candidates)
            found.append(Assignment(dataset, use, None, reasons))
    return found


def sources_for(assignments: list[Assignment], dataset: str) -> frozenset[str]:
    """The vendors *dataset* may ask, whatever their role."""
    return frozenset(
        item.source for item in assignments if item.dataset == dataset and item.source is not None
    )


def primary(assignments: list[Assignment], dataset: str) -> str | None:
    """The vendor *dataset*'s rows come from in this lake, or ``None``."""
    return next(
        (
            item.source
            for item in assignments
            if item.dataset == dataset and item.use.role == "primary"
        ),
        None,
    )


def lost(assignments: list[Assignment], datasets: set[str] | None = None) -> list[str]:
    """One line per empty role: what the lake goes without."""
    return [
        f"{item.dataset}: no {item.use.role} source, so {item.use.without}"
        for item in assignments
        if item.source is None
        and not item.reason.startswith("no use without")
        and (datasets is None or item.dataset in datasets)
    ]
