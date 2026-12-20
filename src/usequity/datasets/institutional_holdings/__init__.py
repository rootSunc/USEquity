"""What institutional investment managers held, from Form 13F."""

from usequity.datasets.institutional_holdings.spec import SPEC
from usequity.roles import Use

ROLES = (
    Use(
        "primary",
        ("sec",),
        gives="institutional holdings and their reports, from SEC's Form 13F data sets",
        without="institutional holdings and reports are not refreshed",
    ),
)

__all__ = ["ROLES", "SPEC"]
