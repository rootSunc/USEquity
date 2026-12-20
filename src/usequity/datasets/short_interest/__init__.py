"""FINRA short interest, by ticker and settlement date."""

from usequity.datasets.short_interest.spec import SPEC
from usequity.roles import Use

ROLES = (
    Use(
        "primary",
        ("finra",),
        gives="short interest twice a month, from FINRA's consolidated short interest",
        without="short interest is not refreshed",
    ),
)

__all__ = ["ROLES", "SPEC"]
