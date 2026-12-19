"""The U.S. Department of the Treasury: its daily par yield curve.

The Treasury publishes the curve itself, each business day in the late
afternoon, as a CSV per year. A work of the U.S. Government, it is in the
public domain and may be passed on. It takes no key and states no limit;
it is asked once a run, for the current year (every year on the first run).
The requests and parsing are :mod:`usequity.datasets.treasury_rates.treasury`.
"""

from __future__ import annotations

from usequity.sources import Info

NAME = "treasury"
INFO = Info(
    name=NAME,
    title="U.S. Department of the Treasury",
    url="https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics",
    official=True,
    # A work of the U.S. Government: public domain.
    redistributable=True,
    credentials={},
    min_interval=1.0,
    limits="no key and no published limit; one request a year of data",
    headers=lambda _values: {},
)
