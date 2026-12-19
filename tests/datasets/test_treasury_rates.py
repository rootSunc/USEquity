"""treasury_rates: the Treasury's yearly CSV, and refreshing it in a lake."""

from __future__ import annotations

from datetime import UTC, date, datetime
from urllib.parse import parse_qs, urlparse

import pytest
from equitylake_core.extensions import ExtensionUnavailableError
from equitylake_core.source import Fetcher, Policy, Response

from usequity import REGISTRY, USLake
from usequity.datasets.treasury_rates.treasury import parse_curve, tenor
from usequity.health import Report
from usequity.steps.rates import refresh


def test_tenors_read_as_published():
    assert tenor("1 Mo") == ("1M", 1.0)
    assert tenor("1.5 Month") == ("1.5M", 1.5)
    assert tenor("30 Yr") == ("30Y", 360.0)
    assert tenor("Date") is None


def test_an_unknown_column_is_refused_not_dropped():
    with pytest.raises(ValueError, match="unknown tenor"):
        parse_curve(b'Date,"1 Mo","BC_3M"\n01/02/2024,5.5,5.4\n')


@pytest.fixture
def lake(tmp_path):
    try:
        return USLake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))


def test_the_first_refresh_reads_every_year_and_later_ones_from_the_last_stored(lake):
    asked: list[int] = []

    def transport(url, headers, timeout):
        year = int(parse_qs(urlparse(url).query)["field_tdr_date_value"][0])
        asked.append(year)
        return Response(200, f'Date,"3 Mo","10 Yr"\n06/03/{year},4.1,4.5\n'.encode())

    fetcher = Fetcher({"treasury": Policy("treasury")}, transport=transport, sleep=lambda _: None)
    report = Report()
    refresh(lake, fetcher, report, datetime(2026, 12, 18, 23, tzinfo=UTC))
    assert not report.failures and asked == list(range(1990, 2027))
    stored = lake.load("treasury_rates")
    assert stored.height == 2 * 37 and set(stored["source"]) == {"treasury"}
    asked.clear()
    refresh(lake, fetcher, Report(), datetime(2027, 1, 5, 23, tzinfo=UTC))
    assert asked == [2026, 2027]
    assert lake.load("treasury_rates", start=date(2027, 1, 1))["tenor"].to_list() == ["10Y", "3M"]
