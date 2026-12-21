"""EquityHistorical from the local lake."""

from __future__ import annotations

from typing import Any

from openbb_core.provider.abstract.fetcher import Fetcher
from openbb_core.provider.standard_models.equity_historical import (
    EquityHistoricalData,
    EquityHistoricalQueryParams,
)

from openbb_usequity.lake import historical


class UsequityEquityHistoricalQueryParams(EquityHistoricalQueryParams):
    """Historical bars from the local lake."""


class UsequityEquityHistoricalData(EquityHistoricalData):
    """One stored daily bar."""


class UsequityEquityHistoricalFetcher(
    Fetcher[UsequityEquityHistoricalQueryParams, list[UsequityEquityHistoricalData]]
):
    """Read daily bars from the local lake."""

    require_credentials = False

    @staticmethod
    def transform_query(params: dict[str, Any]) -> UsequityEquityHistoricalQueryParams:
        return UsequityEquityHistoricalQueryParams(**params)

    @staticmethod
    def extract_data(
        query: UsequityEquityHistoricalQueryParams,
        credentials: dict[str, str] | None,
        **kwargs: Any,
    ) -> list[dict]:
        return historical(query.symbol, query.start_date, query.end_date)

    @staticmethod
    def transform_data(
        query: UsequityEquityHistoricalQueryParams,
        data: list[dict],
        **kwargs: Any,
    ) -> list[UsequityEquityHistoricalData]:
        return [UsequityEquityHistoricalData.model_validate(row) for row in data]
