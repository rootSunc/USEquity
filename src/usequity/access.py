"""Which vendors a lake may ask, with which credentials, and who fills each role.

Combine the lake's settings, separately stored credentials, and market registry.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from equitylake_core.source import Policy

from usequity.config import LAKE_FILE, credentials_path, lake_settings, read_toml
from usequity.market import roles, vendors
from usequity.roles import Assignment, resolve
from usequity.sources import Info


@dataclass(frozen=True)
class SourceState:
    """Whether one source will be asked, and why not when it will not."""

    name: str
    used: bool
    reason: str


def _credentials(source: Info, stored: dict) -> dict[str, str]:
    section = stored.get(source.name) or {}
    return {
        field: os.environ.get(variable) or str(section.get(field) or "")
        for field, variable in source.credentials.items()
    }


def source_states(root: str | Path | None = None) -> list[SourceState]:
    """Every known source, with whether this lake and these credentials allow it."""
    stored = read_toml(credentials_path())
    switches = lake_settings(root).get("sources") or {}
    known = vendors()
    states = []
    for source in known.values():
        values = _credentials(source, stored)
        switch = (switches.get(source.name) or {}).get("enabled")
        if switch is False:
            states.append(SourceState(source.name, False, f"turned off in {LAKE_FILE}"))
        elif source.opt_in and switch is not True:
            states.append(
                SourceState(
                    source.name,
                    False,
                    f"unofficial: used only when {LAKE_FILE} says [sources.{source.name}] "
                    "enabled = true",
                )
            )
        elif not source.credentials:
            states.append(SourceState(source.name, True, f"turned on in {LAKE_FILE}"))
        elif source.optional_credentials and not all(values.values()):
            missing = ", ".join(v for f, v in source.credentials.items() if not values[f])
            states.append(
                SourceState(source.name, True, f"no key ({missing}): slower; a free key is faster")
            )
        elif not all(values.values()):
            missing = ", ".join(v for f, v in source.credentials.items() if not values[f])
            states.append(SourceState(source.name, False, f"no credentials ({missing})"))
        else:
            states.append(SourceState(source.name, True, "credentials present"))
    for name in sorted(set(switches) - set(known)):
        if (switches.get(name) or {}).get("enabled") is True:
            states.append(
                SourceState(
                    name,
                    False,
                    f"not installed: {LAKE_FILE} turns on [sources.{name}], but no installed "
                    "package adds it (a plugin, such as usequity-yahoo)",
                )
            )
    return states


def policies(root: str | Path | None = None) -> dict[str, Policy]:
    """The sources that may be asked for the lake at *root*, by name."""
    stored = read_toml(credentials_path())
    used = {state.name for state in source_states(root) if state.used}
    return {
        source.name: Policy(
            source.name,
            min_interval=(
                source.keyed_interval
                if source.keyed_interval is not None and all(_credentials(source, stored).values())
                else source.min_interval
            ),
            concurrency=source.concurrency,
            headers=source.headers(_credentials(source, stored)),
        )
        for source in vendors().values()
        if source.name in used
    }


def assignments(root: str | Path | None = None) -> list[Assignment]:
    """Who fills each role of each dataset in the lake at *root*."""
    usable = {state.name: "" if state.used else state.reason for state in source_states(root)}
    return resolve(roles(), usable, lake_settings(root))


#: Datasets written by another dataset's fetch, which owns their roles.
FED_BY = {
    "security_attributes": "securities",
    "security_aliases": "securities",
    "issuers": "filings",
    "insider_owners": "insider_transactions",
    "insider_footnotes": "insider_transactions",
    "institutional_reports": "institutional_holdings",
}


def unsourced(root: str | Path | None = None) -> set[str]:
    """Datasets fetched from a source that no usable source fills in the lake at *root*."""
    found = assignments(root)
    roles = {item.dataset for item in found}
    filled = {item.dataset for item in found if item.use.role == "primary" and item.source}
    fetched = roles | {name for name, owner in FED_BY.items() if owner in roles}
    return {name for name in fetched if FED_BY.get(name, name) not in filled}
