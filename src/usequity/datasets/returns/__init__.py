"""Daily total and price returns, with a delisting return on each delisted security's last bar."""

from usequity.datasets.returns.derive import chain, delisting_returns, derive
from usequity.datasets.returns.spec import BASES, FLAGS, SPEC

__all__ = ["BASES", "FLAGS", "SPEC", "chain", "delisting_returns", "derive"]
