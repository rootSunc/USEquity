"""Split and dividend factors, one row per ex-date that changes earlier prices."""

from usequity.datasets.adj_factors.derive import derive
from usequity.datasets.adj_factors.spec import SPEC

__all__ = ["SPEC", "derive"]
