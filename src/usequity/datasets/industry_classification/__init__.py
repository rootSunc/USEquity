"""Each issuer's SEC industry code over time, kept from the day the lake first saw it."""

from usequity.datasets.industry_classification.derive import advance
from usequity.datasets.industry_classification.spec import SPEC, START_BASES

__all__ = ["SPEC", "START_BASES", "advance"]
