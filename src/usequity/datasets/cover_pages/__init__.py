"""Cover-page share counts, by class, with the symbols each class trades under."""

from usequity.datasets.cover_pages.spec import SPEC
from usequity.roles import Use

ROLES = (
    Use(
        "primary",
        ("sec",),
        gives="cover-page share counts by class, from SEC's Financial Statement and Notes data sets",
        without="cover pages and shares outstanding are not refreshed",
    ),
)

__all__ = ["ROLES", "SPEC"]
