"""Fails to deliver, by settlement day and CUSIP."""

from usequity.datasets.fails_to_deliver.spec import SPEC
from usequity.roles import Use

ROLES = (
    Use(
        "primary",
        ("sec",),
        gives="fails to deliver by settlement day, and the CUSIPs they name",
        without="fails to deliver and security CUSIPs are not refreshed",
    ),
)

__all__ = ["ROLES", "SPEC"]
