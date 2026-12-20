"""Insider transactions and holdings from Forms 3, 4 and 5."""

from usequity.datasets.insider_transactions.spec import ENTRIES, SPEC
from usequity.roles import Use

ROLES = (
    Use(
        "primary",
        ("sec",),
        gives="insider transactions and their reporting owners, from Forms 3, 4 and 5",
        without="insider transactions and owners are not refreshed",
    ),
)

__all__ = ["ENTRIES", "ROLES", "SPEC"]
