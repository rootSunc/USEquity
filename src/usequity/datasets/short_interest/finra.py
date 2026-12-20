"""FINRA's ``consolidatedShortInterest``: a settlement date's rows, 5,000 a page.

The dataset is partitioned by settlement date and can only be asked for one
at a time; the partitions list says which exist. Tickers write a class with a
slash (``BRK/B``); the lake writes a dot.
"""

from __future__ import annotations

import json
from datetime import date

import polars as pl
from equitylake_core.source import FetchError, Request

from usequity.sources.finra import NAME

DATA_URL = "https://api.finra.org/data/group/otcMarket/name/consolidatedShortInterest"
PARTITIONS_URL = "https://api.finra.org/partitions/group/otcMarket/name/consolidatedShortInterest"
PAGE = 5000

SCHEMA = {
    "settlement_date": pl.Date,
    "symbol": pl.String,
    "issue_name": pl.String,
    "market": pl.String,
    "short_interest": pl.Float64,
    "previous_short_interest": pl.Float64,
    "average_daily_volume": pl.Float64,
    "days_to_cover": pl.Float64,
    "split": pl.Boolean,
    "revised": pl.Boolean,
}


def partitions_request() -> Request:
    return Request(NAME, "short-interest/partitions", PARTITIONS_URL)


def settlement_dates(body: bytes) -> list[date]:
    """The settlement dates FINRA has published, oldest first."""
    answer = json.loads(body)
    found = {
        date.fromisoformat(item["partitions"][0])
        for item in answer.get("availablePartitions", [])
        if item.get("partitions")
    }
    return sorted(found)


def page_request(day: date, offset: int = 0) -> Request:
    body = json.dumps(
        {
            "limit": PAGE,
            "offset": offset,
            "compareFilters": [
                {
                    "compareType": "EQUAL",
                    "fieldName": "settlementDate",
                    "fieldValue": day.isoformat(),
                }
            ],
        },
        sort_keys=True,
    ).encode()
    # A page of 5,000 rows is 2 MB and can be asked again: not kept in the raw archive.
    return Request(
        NAME,
        f"short-interest/{day.isoformat()}/{offset}",
        DATA_URL,
        body=body,
        archive=False,
        cells=((day.isoformat(), ""),),
    )


def _flag(value) -> bool:
    return value not in (None, "", "N", "n", False)


def parse_short_interest(body: bytes) -> pl.DataFrame:
    """The rows of one page (:data:`SCHEMA`)."""
    answer = json.loads(body) if body.strip() else []
    if not isinstance(answer, list):
        raise ValueError(f"not a page of short interest: {str(answer)[:200]}")
    rows = [
        (
            date.fromisoformat(item["settlementDate"]),
            str(item["symbolCode"]).strip().upper().replace("/", "."),
            item.get("issueName"),
            item.get("marketClassCode"),
            item.get("currentShortPositionQuantity"),
            item.get("previousShortPositionQuantity"),
            item.get("averageDailyVolumeQuantity"),
            item.get("daysToCoverQuantity"),
            _flag(item.get("stockSplitFlag")),
            _flag(item.get("revisionFlag")),
        )
        for item in answer
        if item.get("symbolCode") and item.get("settlementDate")
    ]
    return pl.DataFrame(rows, schema=SCHEMA, orient="row")


class SettlementDates:
    """Every page of each settlement date in *days*."""

    def __init__(self, days: list[date]):
        self.days = days

    def plan(self, gaps: pl.DataFrame) -> list[Request]:
        del gaps
        return [page_request(day) for day in self.days]

    def following(self, request: Request, body: bytes, earlier: list[bytes]) -> Request | None:
        try:
            count = len(json.loads(body)) if body.strip() else 0
        except ValueError as exc:
            raise FetchError(request, f"unreadable page ({exc})") from exc
        if count < PAGE:
            return None
        day, offset = request.key.split("/")[1:]
        return page_request(date.fromisoformat(day), int(offset) + PAGE)

    def parse(self, request: Request, body: bytes) -> pl.DataFrame:
        try:
            return parse_short_interest(body)
        except (ValueError, KeyError) as exc:
            raise FetchError(request, f"unreadable page ({exc})") from exc


class Partitions:
    """The settlement dates FINRA lists."""

    def plan(self, gaps: pl.DataFrame) -> list[Request]:
        del gaps
        return [partitions_request()]

    def parse(self, request: Request, body: bytes) -> pl.DataFrame:
        del request
        return pl.DataFrame(
            {"settlement_date": settlement_dates(body)}, schema={"settlement_date": pl.Date}
        )
