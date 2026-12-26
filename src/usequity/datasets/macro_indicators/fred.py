"""FRED public graph CSV requests and parser for ``macro_indicators``.

Each series is one CSV with a header of ``observation_date,<SERIES_ID>`` (or
legacy ``DATE,<SERIES_ID>``) and one row per calendar observation. Missing
values appear as ``.`` and are skipped.
"""

from __future__ import annotations

import csv
import io
import math
from datetime import date

import polars as pl
from equitylake_core.source import Request

from usequity.datasets.macro_indicators.spec import SERIES
from usequity.sources.fred import NAME

URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"

SCHEMA = {
    "obs_date": pl.Date,
    "series_id": pl.String,
    "value": pl.Float64,
    "unit": pl.String,
}


def series_request(series_id: str, since: date | None = None) -> Request:
    params: list[tuple[str, str]] = [("id", series_id)]
    if since is not None:
        params.append(("cosd", since.isoformat()))
    return Request(NAME, f"fred/{series_id}", URL, tuple(params))


def parse_series(body: bytes, series_id: str, unit: str) -> pl.DataFrame:
    """Parse one FRED CSV body into ``SCHEMA`` rows for *series_id*."""
    reader = csv.reader(io.StringIO(body.decode("utf-8-sig")))
    header = next(reader, None)
    if not header or len(header) < 2:
        raise ValueError(f"not a FRED CSV file for {series_id}: {header!r}")
    date_col = header[0].strip().lower()
    value_col = header[1].strip()
    if date_col not in {"observation_date", "date"} or value_col != series_id:
        raise ValueError(f"unexpected FRED CSV header for {series_id}: {header!r}")
    rows: list[tuple[date, str, float, str]] = []
    for line in reader:
        if not line or len(line) < 2:
            continue
        raw_day = line[0].strip()
        raw_val = line[1].strip()
        if not raw_day or not raw_val or raw_val in {".", "N/A", "NaN"}:
            continue
        obs_date = date.fromisoformat(raw_day[:10])
        val = float(raw_val)
        if not math.isfinite(val):
            continue
        rows.append((obs_date, series_id, val, unit))
    return pl.DataFrame(rows, schema=SCHEMA, orient="row")


class MacroSeries:
    """Public FRED CSV requests for every configured macro series."""

    def __init__(
        self,
        series: tuple[tuple[str, str], ...] = SERIES,
        since: dict[str, date | None] | None = None,
    ):
        self.series = tuple(series)
        self.units = dict(self.series)
        self.since = dict(since or {})

    def plan(self, gaps: pl.DataFrame) -> list[Request]:
        return [series_request(sid, self.since.get(sid)) for sid, _ in self.series]

    def following(self, request: Request, body: bytes, earlier: list[bytes]) -> Request | None:
        return None

    def parse(self, request: Request, body: bytes) -> pl.DataFrame:
        series_id = dict(request.params)["id"]
        return parse_series(body, series_id, self.units[series_id])
