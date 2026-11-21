"""Every filing of every issuer the lake follows, with the moment EDGAR accepted it."""

from usequity.datasets.filings.spec import SPEC
from usequity.roles import Use

#: ``issuers`` and ``filings`` come from the same answers.
ROLES = (
    Use(
        "primary",
        ("sec",),
        gives="issuers and their filings, with the moment each was accepted",
        without="issuers, filings, financial facts and fundamentals are not refreshed",
    ),
)

__all__ = ["ROLES", "SPEC"]
