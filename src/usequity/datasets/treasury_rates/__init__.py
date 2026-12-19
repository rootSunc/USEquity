"""The U.S. Treasury's daily par yield curve: the risk-free rate at every tenor."""

from usequity.datasets.treasury_rates.spec import SPEC
from usequity.roles import Use

ROLES = (
    Use(
        "primary",
        ("treasury",),
        gives="the daily par yield curve, as the Treasury publishes it",
        without="treasury rates are not refreshed",
    ),
)

__all__ = ["ROLES", "SPEC"]
