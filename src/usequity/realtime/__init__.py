"""Realtime US quotes: ``usequity.quote``, ``market``, ``watch``, ``intraday``, ``bars`` (:mod:`.api`).

Built on the core's realtime interface (:mod:`equitylake_core.realtime`): Alpaca's
two free feeds (:mod:`.alpaca`) and the US market (:mod:`.market`). Nothing here
writes to the lake.
"""

from equitylake_core.realtime import (
    Limits,
    RealtimeLimitError,
    RealtimeReceipt,
    RealtimeResult,
    RealtimeUnavailable,
    Session,
    UnknownSymbol,
)

from usequity.realtime.api import (
    Client,
    bars,
    intraday,
    intraday_with_receipt,
    market,
    market_with_receipt,
    quote,
    quote_with_receipt,
    watch,
)

__all__ = [
    "Client",
    "Limits",
    "RealtimeLimitError",
    "RealtimeReceipt",
    "RealtimeResult",
    "RealtimeUnavailable",
    "Session",
    "UnknownSymbol",
    "bars",
    "intraday",
    "intraday_with_receipt",
    "market",
    "market_with_receipt",
    "quote",
    "quote_with_receipt",
    "watch",
]
