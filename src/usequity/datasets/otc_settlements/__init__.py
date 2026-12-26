"""Reviewed outcomes for holdings that continued off exchange."""

from usequity.datasets.otc_settlements.spec import SPEC
from usequity.roles import Use

ROLES = (
    Use(
        "primary",
        ("finra",),
        gives="reviewed Daily List outcomes for securities that moved to the OTC market",
        without="OTC outcomes remain unavailable unless already stored",
    ),
)
__all__ = ["ROLES", "SPEC"]
