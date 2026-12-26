"""Daily US macro and market-risk indicators from public FRED CSVs."""

from usequity.datasets.macro_indicators.spec import SERIES, SPEC
from usequity.roles import Use

ROLES = (
    Use(
        "primary",
        ("fred",),
        gives="daily US macro and risk indicators (VIX, HY credit spread, fed funds)",
        without="macro indicators are not refreshed",
    ),
)

__all__ = ["ROLES", "SERIES", "SPEC"]
