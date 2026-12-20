"""OpenFIGI: the line of the FIGI registration authority's lookup.

FIGIs are dedicated to the public domain, so an identifier taken from here may
be passed on; the names and other descriptions it returns may not be assumed
to be. It answers without a key at 25 requests a minute of 10 lookups each; a
free key raises that to 250 requests of 100 lookups. The lookup itself is
:mod:`usequity.datasets.securities.vendors.openfigi`.
"""

from __future__ import annotations

from usequity.sources import Info

NAME = "openfigi"
INFO = Info(
    name=NAME,
    title="OpenFIGI (Bloomberg, the FIGI registration authority)",
    url="https://www.openfigi.com/api",
    official=True,
    # The identifiers are in the public domain; the descriptions are not ours to pass on.
    redistributable=True,
    credentials={"api_key": "OPENFIGI_API_KEY"},
    optional_credentials=True,
    min_interval=2.5,
    keyed_interval=0.25,
    limits="25 requests a minute of 10 lookups without a key, 250 of 100 with a free key",
    headers=lambda values: {
        "Content-Type": "application/json",
        **({"X-OPENFIGI-APIKEY": values["api_key"]} if values.get("api_key") else {}),
    },
)
#: Lookups per request, without and with a key.
JOBS = 10
KEYED_JOBS = 100
KEY_HEADER = "X-OPENFIGI-APIKEY"
