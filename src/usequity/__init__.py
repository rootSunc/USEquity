"""USEquity: the US market package of EquityLake Core."""

from __future__ import annotations

import os
from pathlib import Path

from equitylake_core.lake import Lake

from usequity.market import REGISTRY

__version__ = "0.2.0"

#: Environment variable naming the lake directory.
ROOT_ENV = "USEQUITY_ROOT"
#: Where the lake is when nothing says otherwise, relative to the working directory.
DEFAULT_ROOT = Path("data") / "us-lake"


def lake_root(root: str | Path | None = None) -> Path:
    """The lake directory: *root*, else ``USEQUITY_ROOT``, else ``data/us-lake``."""
    return Path(root or os.environ.get(ROOT_ENV) or DEFAULT_ROOT).expanduser()


def open_lake(root: str | Path | None = None) -> Lake:
    """The US lake at *root* (see :func:`lake_root`); it must have been made with ``usequity init``."""
    return Lake(lake_root(root), REGISTRY)


__all__ = ["DEFAULT_ROOT", "REGISTRY", "ROOT_ENV", "__version__", "lake_root", "open_lake"]
