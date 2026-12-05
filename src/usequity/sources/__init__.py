"""One module per vendor line: what it is, and how its pages continue.

Each vendor module declares an :class:`Info`: whether the vendor publishes the
data itself or is licensed to, whether what it serves may be passed on, the
credentials it takes and how fast its free plan may be asked. A dataset builds
its own requests and parses the answers (``datasets/<name>/<vendor>.py``).
Datasets do not name vendors in the registry; they say which vendors can fill
which role (``datasets/<name>/__init__.py``).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Info:
    """What one vendor is, as far as choosing it and asking it go."""

    name: str
    title: str
    #: Where to read about it or get a key.
    url: str
    #: The publisher of the data, or a vendor licensed to sell it.
    official: bool
    #: Whether its answers may be passed on to others (a published snapshot).
    redistributable: bool
    #: Credential field to the environment variable that overrides it; empty
    #: when the vendor takes none.
    credentials: dict[str, str]
    #: Seconds between requests on the free plan.
    min_interval: float
    #: The free plan's limits, in a few words.
    limits: str
    #: Request headers from the credential values.
    headers: Callable[[dict[str, str]], dict[str, str]]
    #: Requests that may be in flight at once (the pace still holds across them).
    concurrency: int = 1
    #: Used only when a lake's ``lake.toml`` turns it on (an unofficial source).
    opt_in: bool = False
    #: Asked without credentials too; a key only makes it faster.
    optional_credentials: bool = False
    #: Seconds between requests when the optional key is present.
    keyed_interval: float | None = None
