"""OpenFIGI: the FIGI of a ticker, from the registration authority's own lookup.

FIGIs are dedicated to the public domain, so an identifier taken from here may
be passed on; the names and other descriptions it returns may not be assumed
to be. A share-class FIGI names one class of shares for good: it does not
change with the ticker or the exchange and is never given to another security.

A ticker is looked up among listed and delisted equities on the US composite.
The answer lists the securities whose last ticker it was, so a ticker a later
security took over can return that one: :func:`choose` keeps a candidate only
when its name agrees with the name the lake already has.

It answers without a key at 25 requests a minute of 10 lookups each; a free
key raises that to 250 requests of 100 lookups.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence

from equitylake_core.source import Request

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
MAPPING_URL = "https://api.openfigi.com/v3/mapping"
#: Lookups per request, without and with a key.
JOBS = 10
KEYED_JOBS = 100
KEY_HEADER = "X-OPENFIGI-APIKEY"

_WORD = re.compile(r"[a-z0-9]+")
#: Words that say what kind of thing a security is, not which one.
_GENERIC = frozenset(
    "a b c inc corp corporation co company ltd limited plc holdings holding group class "
    "common stock shares share ordinary of the and trust fund etf sa nv lp llc incorporated "
    "new de acquisition series units unit warrant warrants depositary american".split()
)


def mapping_requests(symbols: Sequence[str], *, keyed: bool) -> list[Request]:
    """Requests looking up *symbols* (in the lake's spelling, ``BRK.B``), in batches."""
    size = KEYED_JOBS if keyed else JOBS
    requests = []
    for at in range(0, len(symbols), size):
        batch = list(symbols[at : at + size])
        jobs = [
            {
                "idType": "TICKER",
                "idValue": symbol.replace(".", "/"),
                "exchCode": "US",
                "marketSecDes": "Equity",
                "includeUnlistedEquities": True,
            }
            for symbol in batch
        ]
        body = json.dumps(jobs).encode()
        requests.append(
            Request(
                NAME,
                f"mapping/{hashlib.sha256(body).hexdigest()[:16]}",
                MAPPING_URL,
                body=body,
            )
        )
    return requests


def parse_mapping(symbols: Sequence[str], body: bytes) -> dict[str, list[dict]]:
    """The candidates for each of *symbols*, the batch *body* answers, in order."""
    answers = json.loads(body)
    if not isinstance(answers, list) or len(answers) != len(symbols):
        raise ValueError("an OpenFIGI answer must hold one result per lookup")
    return {
        symbol: [item for item in (answer.get("data") or []) if isinstance(item, dict)]
        for symbol, answer in zip(symbols, answers, strict=True)
    }


def _words(name: str | None) -> list[str]:
    return [word for word in _WORD.findall((name or "").lower()) if word not in _GENERIC]


def same_name(ours: str | None, theirs: str | None) -> bool:
    """Whether two descriptions of a security name the same issuer.

    OpenFIGI abbreviates (``INVESCO EMRG MRKTS DEBT VAL``), so a word of ours
    counts when one of theirs is the same, starts with its first three letters
    or is a prefix of it; half of our distinctive words must count.
    """
    mine, other = _words(ours), _words(theirs)
    if not mine or not other:
        return False

    def found(word: str) -> bool:
        return any(
            word == item
            or (len(item) >= 2 and (word.startswith(item) or item.startswith(word)))
            or (len(item) >= 2 and item[:3] == word[:3])
            for item in other
        )

    return sum(found(word) for word in mine) * 2 >= len(mine)


def choose(name: str | None, candidates: list[dict]) -> tuple[str, str | None] | None:
    """The (share-class FIGI, composite FIGI) of the one candidate named like *name*.

    ``None`` when no candidate's name agrees, or when candidates of more than
    one share class do.
    """
    agreeing = [
        item
        for item in candidates
        if item.get("shareClassFIGI") and same_name(name, item.get("name"))
    ]
    classes = {item["shareClassFIGI"] for item in agreeing}
    if len(classes) != 1:
        return None
    item = agreeing[0]
    return item["shareClassFIGI"], item.get("compositeFIGI")
