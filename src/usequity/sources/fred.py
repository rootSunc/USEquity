"""Federal Reserve Bank of St. Louis (FRED): public daily macro and risk CSVs.

FRED publishes daily market-risk and policy-rate series as public CSV downloads
without an API key (for example CBOE VIX ``VIXCLS``, ICE BofA US High Yield
OAS ``BAMLH0A0HYM2``, and Effective Federal Funds Rate ``DFF``). Because FRED
aggregates third-party licensed series alongside Federal Reserve series, the
answers are marked non-redistributable. Requests and parsing live in
:mod:`usequity.datasets.macro_indicators.fred`.
"""

from __future__ import annotations

from usequity.sources import Info

NAME = "fred"
INFO = Info(
    name=NAME,
    title="Federal Reserve Bank of St. Louis (FRED)",
    url="https://fred.stlouisfed.org",
    official=True,
    # Aggregates third-party index series (Cboe VIX, ICE BofA HY OAS) alongside
    # Federal Reserve releases: for personal research, not redistribution.
    redistributable=False,
    credentials={},
    min_interval=1.0,
    limits="no key; public FRED graph CSV, one request per series",
    headers=lambda _values: {},
)
