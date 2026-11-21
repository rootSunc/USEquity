"""XBRL facts as filed, once per filing that reported them."""

from usequity.datasets.financial_facts.spec import SPEC
from usequity.roles import Use

ROLES = (
    Use(
        "primary",
        ("sec",),
        gives="every undimensioned XBRL fact, once per filing that reported it",
        without="financial facts and fundamentals are not refreshed",
    ),
)

__all__ = ["ROLES", "SPEC"]
