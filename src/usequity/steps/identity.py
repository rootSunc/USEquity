"""Rebuild securities and their attributes, then record that the weekly refresh ran."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from equitylake_core.lake import Commit, Lake
from equitylake_core.source import Fetcher

from usequity.datasets import securities
from usequity.health import refreshed_label
from usequity.roles import Assignment, sources_for
from usequity.sources import alpaca, openfigi


def refresh(
    lake: Lake,
    fetcher: Fetcher,
    moment: datetime,
    roles: list[Assignment],
    notes: list[str] | None = None,
    progress: Callable[[str], None] = lambda _line: None,
) -> Commit | None:
    """Replace ``securities`` and ``security_attributes`` from the reference list."""
    found, history = securities.fetch(
        fetcher,
        moment.date(),
        Lake.load(lake, "security_attributes"),
        renames=alpaca.NAME in sources_for(roles, "securities"),
        traded=lambda symbols: securities.traded_in(lake, symbols),
        figis=openfigi.NAME in sources_for(roles, "securities"),
        known=Lake.load(lake, "securities"),
        listed=securities.first_bars(lake),
        progress=progress,
        notes=notes,
    )
    with lake.write(f"identity-{moment:%Y%m%d}") as write:
        write.replace("securities", found)
        write.replace("security_attributes", history)
        # Recorded even when nothing changed: the weekly rebuild was done.
        write.empty("securities", [refreshed_label(moment.date())])
        write.empty("security_attributes", [refreshed_label(moment.date())])
        return write.commit(message=f"identity {moment.date()}")
