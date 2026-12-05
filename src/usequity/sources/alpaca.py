"""Alpaca market data: the line.

The free plan allows 200 requests a minute and refuses anything from the last
15 minutes. Bars, trades and corporate actions are separate datasets; each
builds its own requests and parses its own answers. They share this page size
and :func:`next_page` (a ``next_page_token``).
"""

from __future__ import annotations

import json

from equitylake_core.source import Request

from usequity.sources import Info

NAME = "alpaca"
INFO = Info(
    name=NAME,
    title="Alpaca market data",
    url="https://alpaca.markets/",
    official=True,
    redistributable=False,
    credentials={"api_key": "APCA_API_KEY_ID", "api_secret": "APCA_API_SECRET_KEY"},
    # The free plan allows 200 requests a minute.
    min_interval=0.35,
    limits="200 requests a minute; nothing from the last 15 minutes",
    headers=lambda values: {
        "APCA-API-KEY-ID": values["api_key"],
        "APCA-API-SECRET-KEY": values["api_secret"],
    },
)
#: Symbols per request: a few thousand fit a URL, and a day of them fits a page.
SYMBOLS_PER_REQUEST = 1500
PAGE_ROWS = 10000


def next_page(request: Request, body: bytes) -> Request | None:
    """The request for the page after *body*, if it names one."""
    token = json.loads(body).get("next_page_token")
    if not token:
        return None
    base = request.key.split("#")[0]
    page = int(request.key.partition("#")[2] or 1) + 1
    return Request(
        NAME, f"{base}#{page}", request.url, request.params, request.archive
    ).with_params(page_token=token)
