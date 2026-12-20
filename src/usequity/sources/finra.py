"""FINRA: short sale volume and short interest, published without a key.

The daily short sale volume files are on FINRA's CDN, one per reporting
facility and day, with a consolidated file from 2018-08. Short interest comes
from FINRA's Query API (``consolidatedShortInterest``), public datasets of
which need no credentials, in pages of up to 5,000 rows. FINRA's terms allow
use, not redistribution, so a published snapshot leaves both out.
"""

from __future__ import annotations

from usequity.sources import Info

NAME = "finra"
INFO = Info(
    name=NAME,
    title="FINRA",
    url="https://www.finra.org/finra-data",
    official=True,
    redistributable=False,
    credentials={},
    min_interval=0.25,
    limits="no key; a request every quarter second",
    # The CDN refuses a client without a User-Agent of its own; the API wants JSON both ways.
    headers=lambda values: {
        "User-Agent": "usequity",
        "Accept": "application/json",
        "Content-Type": "application/json",
    },
    concurrency=4,
)
