"""FINRA daily short sale volume, by ticker and session."""

from usequity.datasets.short_volume.spec import SPEC
from usequity.roles import Use

ROLES = (
    Use(
        "primary",
        ("finra",),
        gives="daily off-exchange short sale volume, from FINRA's Reg SHO files",
        without="short volume is not refreshed",
    ),
)

__all__ = ["ROLES", "SPEC"]
