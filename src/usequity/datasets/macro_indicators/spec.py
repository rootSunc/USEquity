from __future__ import annotations

from datetime import time, timedelta

from equitylake_core.coverage import Coverage
from equitylake_core.spec import DatasetSpec, Rule

#: Built-in FRED series fetched for US market-regime and macro research:
#: ``(series_id, unit)``.
SERIES: tuple[tuple[str, str], ...] = (
    ("VIXCLS", "index"),
    ("BAMLH0A0HYM2", "percent"),
    ("DFF", "percent"),
)

SPEC = DatasetSpec(
    name="macro_indicators",
    description=(
        "Daily US macro and market-risk indicators published as public CSVs by FRED: "
        "CBOE Volatility Index (`VIXCLS`, index points, from 1990), ICE BofA US High "
        "Yield Index Option-Adjusted Spread (`BAMLH0A0HYM2`, percentage points, a rolling "
        "three-year download since April 2026), and Effective Federal Funds Rate (`DFF`, percent a year, from "
        "1954). Holiday or unpublished entries (`.` in FRED CSV) are omitted. Calendars "
        "follow each publisher. Observation dates do not establish availability. "
        "The CSVs omit release times and revision history, so as_of is unsupported."
    ),
    columns={
        # Observation date published by FRED.
        "obs_date": "DATE",
        # FRED series identifier (e.g. VIXCLS, BAMLH0A0HYM2, DFF).
        "series_id": "VARCHAR",
        # Published numeric level in `unit`.
        "value": "DOUBLE",
        # Measurement unit: index or percent.
        "unit": "VARCHAR",
        "source": "VARCHAR",
    },
    key=("obs_date", "series_id"),
    time="obs_date",
    sort=("series_id", "obs_date"),
    coverage=Coverage("day", by="write", lag=timedelta(days=1)),
    ready_at=time(6, 30),
    rules=(
        Rule("series_id_nonempty", "length(trim(series_id)) > 0"),
        Rule("value_finite", "value IS NOT NULL AND NOT isnan(value) AND NOT isinf(value)"),
    ),
)
