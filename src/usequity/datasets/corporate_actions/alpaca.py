"""Alpaca corporate actions, under the tickers in use on the ex-date.

Alpaca is asked for the types Massive does not have (spin-offs, mergers,
rights, worthless removals) and for splits, reverse splits and stock
dividends, which are kept beside Massive's as a check on them. A merger is
filed under the acquiree's ticker on the day it took effect; a stock merger's
``new_shares`` is acquirer shares per acquiree share. Measured 2016-2026
(2026-12-09): about 25 pages, mergers from 2020 on.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date

import polars as pl
from equitylake_core.source import Request

from usequity.datasets.corporate_actions.filing import WITNESS
from usequity.sources.alpaca import NAME, next_page

ACTIONS_URL = "https://data.alpaca.markets/v1/corporate-actions"
#: The types asked for, in Alpaca's spelling.
TYPES = (
    "forward_split",
    "reverse_split",
    "stock_dividend",
    "spin_off",
    "cash_merger",
    "stock_merger",
    "stock_and_cash_merger",
    "rights_distribution",
    "worthless_removal",
)

#: Tickers per request for dividends.
DIVIDEND_SYMBOLS = 200

PAGE = {
    "symbol": pl.String,
    "ex_date": pl.Date,
    "action_type": pl.String,
    "split_from": pl.Float64,
    "split_to": pl.Float64,
    "cash": pl.Float64,
    "currency": pl.String,
    "new_symbol": pl.String,
    "new_shares": pl.Float64,
    "kind": pl.String,
    "action_id": pl.String,
}


def actions_request(start: date, end: date) -> Request:
    """Every action of :data:`TYPES` with an ex-date from *start* to *end*."""
    return Request(
        NAME,
        f"actions/{start}/{end}",
        ACTIONS_URL,
        (
            ("types", ",".join(TYPES)),
            ("start", start.isoformat()),
            ("end", end.isoformat()),
            ("limit", "1000"),
        ),
    )


class Actions:
    """Alpaca actions whose ex-date falls in [*start*, *end*].

    Few enough that the step reports once, after ``gather`` returns. Pages
    follow the line's ``next_page``.
    """

    def __init__(self, start: date, end: date):
        self.start, self.end = start, end

    def plan(self, gaps: pl.DataFrame) -> list[Request]:
        del gaps
        return [replace(actions_request(self.start, self.end), cells=(("write", ""),))]

    def following(self, request: Request, body: bytes, earlier: list[bytes]) -> Request | None:
        return next_page(request, body)

    def parse(self, request: Request, body: bytes) -> pl.DataFrame:
        return parse_actions(body)


class Dividends:
    """Alpaca cash dividends of *symbols* with an ex-date from *start* to *end*.

    They settle whose a Massive dividend is (``filing``); the lake does not
    store them.
    """

    def __init__(self, symbols: list[str], start: date, end: date):
        self.symbols, self.start, self.end = sorted(set(symbols)), start, end

    def plan(self, gaps: pl.DataFrame) -> list[Request]:
        del gaps
        batches = (
            self.symbols[at : at + DIVIDEND_SYMBOLS]
            for at in range(0, len(self.symbols), DIVIDEND_SYMBOLS)
        )
        return [
            Request(
                NAME,
                f"dividends/{self.start}/{self.end}/{batch[0]}",
                ACTIONS_URL,
                (
                    ("types", "cash_dividend"),
                    ("symbols", ",".join(batch)),
                    ("start", self.start.isoformat()),
                    ("end", self.end.isoformat()),
                    ("limit", "1000"),
                ),
                cells=(("write", ""),),
            )
            for batch in batches
        ]

    def following(self, request: Request, body: bytes, earlier: list[bytes]) -> Request | None:
        return next_page(request, body)

    def parse(self, request: Request, body: bytes) -> pl.DataFrame:
        return parse_dividends(body)


def parse_dividends(body: bytes) -> pl.DataFrame:
    """One page of cash dividends: the ticker of the day, the ex-date and the cash."""
    found = (json.loads(body).get("corporate_actions") or {}).get("cash_dividends") or []
    rows = [
        {"symbol": r["symbol"], "ex_date": _day(r, "ex_date"), "cash": float(r["rate"])}
        for r in found
        if r.get("symbol") and r.get("ex_date") and r.get("rate")
    ]
    return pl.DataFrame(rows, schema=WITNESS)


def _day(record: dict, *fields: str) -> date | None:
    for name in fields:
        if record.get(name):
            return date.fromisoformat(record[name])
    return None


def _positive(*values) -> bool:
    return all((value or 0) > 0 for value in values)


def _row(symbol: str, ex_date: date | None, action: str, record: dict, **fields) -> dict:
    return {
        "symbol": symbol,
        "ex_date": ex_date,
        "action_type": action,
        "kind": fields.pop("kind", action),
        "action_id": record.get("id"),
        **fields,
    }


def _split(record: dict, action: str) -> dict | None:
    old, new = record.get("old_rate"), record.get("new_rate")
    if not (record.get("symbol") and _positive(old, new)) or old == new:
        return None
    return _row(
        record["symbol"],
        _day(record, "ex_date", "process_date"),
        action,
        record,
        split_from=float(old),
        split_to=float(new),
    )


def _stock_dividend(record: dict) -> dict | None:
    if not (record.get("symbol") and (record.get("rate") or 0) > 1):
        return None
    return _row(
        record["symbol"],
        _day(record, "ex_date", "process_date"),
        "stock_dividend",
        record,
        split_from=1.0,
        split_to=float(record["rate"]),
    )


def _distribution(record: dict, action: str) -> dict | None:
    """A spin-off or rights: each ``source_symbol`` share gets ``new_rate / source_rate``."""
    rate = record.get("new_rate", record.get("rate"))
    source_rate = record.get("source_rate", 1)
    if not (
        record.get("source_symbol")
        and record.get("new_symbol")
        and record["new_symbol"] != record["source_symbol"]
        and _positive(source_rate, rate)
    ):
        return None
    return _row(
        record["source_symbol"],
        _day(record, "ex_date", "process_date"),
        action,
        record,
        new_symbol=record["new_symbol"],
        new_shares=rate / source_rate,
    )


def _merger(record: dict, kind: str) -> dict | None:
    if not record.get("acquiree_symbol"):
        return None
    day = _day(record, "effective_date", "process_date")
    if kind == "cash":
        if record.get("rate") is None:
            return None
        return _row(
            record["acquiree_symbol"],
            day,
            "cash_merger",
            record,
            cash=float(record["rate"]),
            currency="USD",
            kind=kind,
        )
    if not _positive(record.get("acquirer_rate"), record.get("acquiree_rate", 1)):
        return None
    cash = record.get("cash_rate") if kind == "stock_and_cash" else None
    return _row(
        record["acquiree_symbol"],
        day,
        "stock_merger",
        record,
        new_symbol=record.get("acquirer_symbol") or None,
        new_shares=record["acquirer_rate"] / record.get("acquiree_rate", 1),
        cash=None if cash is None else float(cash),
        currency=None if cash is None else "USD",
        kind=kind,
    )


def _worthless(record: dict) -> dict | None:
    if not record.get("symbol"):
        return None
    return _row(record["symbol"], _day(record, "process_date"), "worthless", record)


_PARSERS = {
    "forward_splits": lambda record: _split(record, "split"),
    "reverse_splits": lambda record: _split(record, "reverse_split"),
    "stock_dividends": _stock_dividend,
    "spin_offs": lambda record: _distribution(record, "spin_off"),
    "rights_distributions": lambda record: _distribution(record, "rights"),
    "cash_mergers": lambda record: _merger(record, "cash"),
    "stock_mergers": lambda record: _merger(record, "stock"),
    "stock_and_cash_mergers": lambda record: _merger(record, "stock_and_cash"),
    "worthless_removals": _worthless,
}


def parse_actions(body: bytes) -> pl.DataFrame:
    """One page of actions as rows of :data:`PAGE`.

    A record without a ticker, a date or the rates its action needs is
    dropped, and so is a split whose ratio is one. Types the lake does not
    take (unit splits, name changes, redemptions) are ignored.
    """
    found = json.loads(body).get("corporate_actions") or {}
    rows = [
        row
        for kind, parse in _PARSERS.items()
        for record in found.get(kind) or []
        if (row := parse(record)) is not None and row["ex_date"] is not None
    ]
    return pl.DataFrame(rows, schema=PAGE)
