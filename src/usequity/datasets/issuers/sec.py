"""SEC's ticker list, and the issuer header of a submissions answer."""

from __future__ import annotations

import json

import polars as pl
from equitylake_core.source import Request

from usequity.sources.sec import NAME, cik10

TICKERS_URL = "https://www.sec.gov/files/company_tickers_exchange.json"


def tickers_request() -> Request:
    """Every company with a listed ticker today, with its CIK and exchange."""
    return Request(NAME, "company_tickers_exchange", TICKERS_URL)


class CompanyTickers:
    """SEC's list of companies that have a ticker today. One request, not paged."""

    def plan(self, gaps: pl.DataFrame) -> list[Request]:
        del gaps
        return [tickers_request()]

    def parse(self, request: Request, body: bytes) -> pl.DataFrame:
        rows = parse_tickers(body)
        schema = {"cik": pl.String, "ticker": pl.String, "exchange": pl.String}
        if not rows:
            return pl.DataFrame(schema=schema)
        return pl.DataFrame(rows, schema=schema, orient="row")


def parse_tickers(body: bytes) -> list[tuple[str, str, str | None]]:
    """``(cik, ticker, exchange)`` for every row of the ticker list."""
    document = json.loads(body)
    fields = document["fields"]
    at = {name: fields.index(name) for name in ("cik", "ticker", "exchange")}
    return [
        (cik10(row[at["cik"]]), str(row[at["ticker"]]), row[at["exchange"]])
        for row in document["data"]
    ]


#: The columns of an issuer row, from the header of a submissions answer.
ISSUER_FIELDS = {
    "name": "name",
    "entity_type": "entityType",
    "sic": "sic",
    "sic_description": "sicDescription",
    "category": "category",
    "fiscal_year_end": "fiscalYearEnd",
    "state_of_incorporation": "stateOfIncorporation",
    "ein": "ein",
}


def parse_issuer(document: dict) -> dict:
    """The issuer row of a parsed submissions answer."""
    row = {"cik": cik10(document["cik"])}
    for column, field in ISSUER_FIELDS.items():
        value = document.get(field)
        row[column] = str(value) if value not in (None, "") else None
    row["tickers"] = [str(t) for t in document.get("tickers") or []]
    row["exchanges"] = [str(e) for e in document.get("exchanges") or [] if e]
    row["former_names"] = [
        str(f["name"]) for f in document.get("formerNames") or [] if f.get("name")
    ]
    return row
