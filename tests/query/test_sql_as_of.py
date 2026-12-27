"""Point-in-time SQL macros generated from ``available`` return what ``load`` does."""

from __future__ import annotations

from datetime import UTC, date, datetime

import polars as pl
import pytest
from equitylake_core.extensions import ExtensionUnavailableError

from usequity import REGISTRY, USLake
from usequity.query import sql

CIK = "0000320193"
EARLY = "0001-24-000001"
LATE = "0001-24-000002"


@pytest.fixture
def lake(tmp_path):
    try:
        made = USLake.init(tmp_path / "lake", REGISTRY)
    except ExtensionUnavailableError as exc:
        pytest.skip(str(exc))
    with made.write("seed") as write:
        write.put(
            "filings",
            pl.DataFrame(
                {
                    "cik": [CIK, CIK],
                    "accession": [EARLY, LATE],
                    "form": ["10-Q", "10-Q/A"],
                    "filed": [date(2024, 3, 1), date(2024, 4, 1)],
                    "accepted_at": [
                        datetime(2024, 3, 1, 21, 0, tzinfo=UTC),
                        datetime(2024, 4, 1, 21, 0, tzinfo=UTC),
                    ],
                }
            ),
        )
        write.put(
            "financial_facts",
            pl.DataFrame(
                {
                    "cik": [CIK, CIK],
                    "accession": [EARLY, LATE],
                    "taxonomy": ["us-gaap", "us-gaap"],
                    "concept": ["Revenues", "Revenues"],
                    "unit": ["USD", "USD"],
                    "period_end": [date(2023, 12, 31), date(2023, 12, 31)],
                    "days": [0, 0],
                    "value": [100.0, 105.0],
                    "filed": [date(2024, 3, 1), date(2024, 4, 1)],
                }
            ),
        )
        write.commit()
    return made


def _values(frame: pl.DataFrame) -> list[float]:
    return frame.sort("accession")["value"].to_list()


def test_filings_as_of_matches_load(lake):
    loaded = lake.load("filings", as_of=date(2024, 3, 1))
    made = sql.query(lake, "SELECT * FROM filings_as_of(DATE '2024-03-01')")
    assert sorted(made["accession"].to_list()) == sorted(loaded["accession"].to_list()) == [EARLY]


def test_facts_as_of_matches_load_through_the_filing_lookup(lake):
    before = lake.load("financial_facts", as_of=date(2024, 3, 15))
    after = lake.load("financial_facts", as_of=date(2024, 4, 2))
    assert _values(before) == [100.0]
    assert _values(after) == [100.0, 105.0]
    early = sql.query(lake, "SELECT * FROM financial_facts_as_of(DATE '2024-03-15')")
    late = sql.query(lake, "SELECT * FROM financial_facts_as_of(DATE '2024-04-02')")
    assert _values(early) == _values(before)
    assert _values(late) == _values(after)


def test_a_timestamp_cutoff_keeps_a_filing_accepted_that_evening(lake):
    moment = "TIMESTAMPTZ '2024-03-01 21:00:00+00'"
    loaded = lake.load("filings", as_of=datetime(2024, 3, 1, 21, 0, tzinfo=UTC))
    made = sql.query(lake, f"SELECT * FROM filings_as_of({moment})")
    assert made["accession"].to_list() == loaded["accession"].to_list() == [EARLY]
