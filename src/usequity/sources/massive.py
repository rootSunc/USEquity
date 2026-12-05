"""Massive (formerly Polygon): the line.

The free plan reaches two years back at five requests a minute. Datasets build
their own requests; a later page is the ``next_url`` the vendor returns
(:func:`next_page`).
"""

from __future__ import annotations

import json

from equitylake_core.source import Request

from usequity.sources import Info

NAME = "massive"
INFO = Info(
    name=NAME,
    title="Massive (formerly Polygon)",
    url="https://massive.com/",
    official=True,
    redistributable=False,
    credentials={"api_key": "MASSIVE_API_KEY"},
    # The free plan allows 5 requests a minute.
    min_interval=13.0,
    limits="5 requests a minute; prices two years back",
    headers=lambda values: {"Authorization": f"Bearer {values['api_key']}"},
)


def next_page(request: Request, body: bytes) -> Request | None:
    """The page after *body*: the vendor hands out its whole address."""
    following = json.loads(body).get("next_url")
    if not following:
        return None
    base = request.key.split("#")[0]
    page = int(request.key.partition("#")[2] or 1) + 1
    return Request(NAME, f"{base}#{page}", following)
